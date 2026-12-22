import json
import logging
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.main import create_app
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, LLMProvider
from src.domain.exceptions import LLMRateLimitError
from src.infrastructure.db.models import Base, ProjectORM, WorkflowEventORM, WorkflowRunORM
from src.infrastructure.llm.litellm_adapter import LiteLLMAdapter
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.observability import (
    MetricsRegistry,
    StructuredJSONFormatter,
    get_recent_spans,
    metrics_registry,
    record_workflow_event,
    workflow_run_context,
)
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMMessage, LLMRequest, LLMResponse, TokenUsage


def test_metrics_endpoint_returns_valid_prometheus_exposition_and_blocks_high_cardinality_labels():
    app = create_app()
    client = TestClient(app)

    metrics_registry.inc_counter(
        "aaise_llm_requests_total",
        labels={"agent": "AGENT_1", "provider": "bedrock", "status": "success"},
    )
    metrics_registry.observe_histogram(
        "aaise_llm_latency_seconds",
        0.42,
        labels={"provider": "bedrock"},
    )

    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text

    expected_metrics = (
        "aaise_llm_requests_total",
        "aaise_llm_errors_total",
        "aaise_llm_failovers_total",
        "aaise_llm_latency_seconds",
        "aaise_llm_tokens_total",
        "aaise_workflows_active",
        "aaise_workflows_total",
        "aaise_approval_wait_seconds",
        "aaise_guardrail_blocks_total",
        "aaise_sandbox_executions_total",
    )
    for name in expected_metrics:
        assert f"# HELP {name}" in body
        assert f"# TYPE {name}" in body
    assert 'aaise_llm_requests_total{agent="AGENT_1",provider="bedrock",status="success"}' in body
    assert "aaise_llm_latency_seconds_bucket" in body
    assert "workflow_run_id=" not in body
    assert "project_id=" not in body

    # High-cardinality labels explicitly rejected
    reg = MetricsRegistry()
    with pytest.raises(ValueError, match="High-cardinality"):
        reg.inc_counter("aaise_llm_requests_total", labels={"workflow_run_id": "run-123"})
    with pytest.raises(ValueError, match="High-cardinality"):
        reg.inc_counter("aaise_llm_requests_total", labels={"project_id": "proj-123"})


def test_structured_json_logs_include_workflow_run_id_and_redact_secrets():
    formatter = StructuredJSONFormatter()
    run_id = str(uuid.uuid4())
    secret_key = "sk-live-secret-observability-1234567890"

    with workflow_run_context(run_id):
        record = logging.LogRecord(
            name="aaise.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Executing agent with leaked key %s",
            args=(secret_key,),
            exc_info=None,
        )
        rendered = formatter.format(record)

    parsed = json.loads(rendered)
    assert parsed["workflow_run_id"] == run_id
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "aaise.test"
    assert secret_key not in parsed["message"]
    assert "REDACTED" in parsed["message"]


@pytest.mark.asyncio
async def test_llm_call_propagates_workflow_run_id_and_emits_span_with_provider_model_latency_tokens():
    class _ObsAgent(BaseAgent):
        def get_system_prompt(self, context: AgentContext) -> str:
            return "Test agent"

        def get_tools(self):
            return []

        async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
            return AgentResult(success=True, summary="ok")

    captured_reqs: list[LLMRequest] = []

    async def fake_complete(req: LLMRequest) -> LLMResponse:
        captured_reqs.append(req)
        if req.provider == LLMProvider.BEDROCK:
            raise LLMRateLimitError("bedrock", req.model, "429 throttled")
        return LLMResponse(
            provider=req.provider,
            model=req.model,
            content="All good",
            usage=TokenUsage(prompt_tokens=30, completion_tokens=20, total_tokens=50),
            latency_ms=145,
            finish_reason="stop",
        )

    adapter = MagicMock(spec=LiteLLMAdapter)
    adapter.complete = AsyncMock(side_effect=fake_complete)
    resolver = LLMProviderResolver(litellm_adapter=adapter)
    agent = _ObsAgent(AgentType.DOC_REVIEWER, resolver=resolver)

    run_id = str(uuid.uuid4())
    ctx = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=".",
        additional_metadata={"workflow_run_id": run_id},
    )

    with workflow_run_context(run_id):
        resp = await agent.execute_llm(ctx, [LLMMessage(role="user", content="Generate TDD for Orders API")])

    assert resp.provider == LLMProvider.GEMINI
    assert captured_reqs and captured_reqs[0].workflow_run_id == run_id

    spans = [s for s in get_recent_spans(20) if s.name == "llm.complete" and s.workflow_run_id == run_id]
    assert spans, "Expected llm.complete span with workflow_run_id"
    latest = spans[-1]
    assert latest.attributes["provider"] == "gemini"
    assert latest.attributes["model"] == "gemini-2.5-flash"
    assert latest.attributes["latency_ms"] == 145
    assert latest.attributes["total_tokens"] == 50
    assert latest.attributes["prompt_tokens"] == 30
    assert latest.attributes["completion_tokens"] == 20

    prom = metrics_registry.render_prometheus()
    assert 'aaise_llm_failovers_total{from_provider="bedrock",to_provider="gemini"}' in prom


def test_record_workflow_event_persists_to_db_and_strips_prompts_and_secrets():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        proj = ProjectORM(name="ObsProj", target_framework="python")
        db.add(proj)
        db.flush()
        run = WorkflowRunORM(project_id=proj.id, status="RUNNING", current_phase="SPECIFICATION")
        db.add(run)
        db.commit()

        secret = "sk-live-super-secret-event-key-99999999"
        record_workflow_event(
            db,
            run.id,
            "WORKFLOW_STARTED",
            phase="SPECIFICATION",
            payload={
                "prompt": "raw sensitive user prompt should be stripped",
                "system_prompt": "internal system prompt should be stripped",
                "systemPrompt": "camelCase system prompt should be stripped",
                "api_key": secret,
                "apiKey": secret,
                "accessToken": secret,
                "note": f"Using key {secret} for diagnostics",
                "status": "RUNNING",
            },
            commit=True,
        )

        rows = db.query(WorkflowEventORM).filter_by(workflow_run_id=run.id).all()
        assert len(rows) == 1
        assert rows[0].event_type == "WORKFLOW_STARTED"
        data = json.loads(rows[0].event_payload)
        assert data["phase"] == "SPECIFICATION"
        assert data["status"] == "RUNNING"
        assert "prompt" not in data
        assert "system_prompt" not in data
        assert "systemPrompt" not in data
        assert "api_key" not in data
        assert "apiKey" not in data
        assert "accessToken" not in data
        assert secret not in rows[0].event_payload
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.mark.asyncio
async def test_unhandled_graph_exception_marks_run_failed_and_persists_workflow_failed_event(
    tmp_path, monkeypatch
):
    from src.application.orchestration.orchestrator_service import OrchestratorService
    from src.infrastructure.db.models import ProjectAgentConfigORM
    from src.infrastructure.git.git_service import GitService
    from src.infrastructure.orchestration.graph_builder import WorkflowGraphBuilder

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        project = ProjectORM(name="CrashObsProj", target_framework="python", custom_workspace_path=str(tmp_path))
        db.add(project)
        db.flush()
        for at in (AgentType.DOC_REVIEWER, AgentType.MAIN_CODING):
            db.add(
                ProjectAgentConfigORM(
                    project_id=project.id,
                    agent_type=at.value,
                    provider="bedrock",
                    model_name="global.anthropic.claude-sonnet-4-6",
                    is_enabled=True,
                )
            )
        db.commit()

        fake_graph = MagicMock()
        fake_graph.ainvoke = AsyncMock(side_effect=RuntimeError("unexpected crash"))
        monkeypatch.setattr(WorkflowGraphBuilder, "build_graph", lambda self: fake_graph)

        svc = OrchestratorService(
            db=db,
            resolver=LLMProviderResolver(),
            git_service=GitService(db=db, base_workspace_dir=str(tmp_path)),
        )

        with pytest.raises(RuntimeError, match="unexpected crash"):
            await svc.start_workflow(project.id, "Build API")

        run_row = db.query(WorkflowRunORM).first()
        assert run_row is not None
        assert run_row.status == "FAILED"

        events = db.query(WorkflowEventORM).filter_by(workflow_run_id=run_row.id).all()
        event_types = [e.event_type for e in events]
        assert "WORKFLOW_STARTED" in event_types
        assert "WORKFLOW_FAILED" in event_types
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
