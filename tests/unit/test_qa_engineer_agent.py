import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.agents.qa_engineer import (
    QAEngineerAgent,
    _capture_created_ids,
    _chain_endpoint_ids,
    _chain_payload_ids,
    parse_planned_http_tests,
)
from src.domain.enums import AgentType, LLMProvider
from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    Base,
    DefectORM,
    ProjectAgentConfigORM,
    ProjectORM,
    TestResultORM,
    TestRunORM,
)
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage


class FakeQALLMAdapter(ILLMGateway):
    def __init__(self, plan_items: list[dict] | None = None):
        self.plan_items = plan_items or [
            {
                "test_key": "TC-01",
                "test_name": "Login contract",
                "category": "CONTRACT",
                "endpoint": "/api/v1/auth/login",
                "http_method": "POST",
                "payload": {"username": "alice"},
                "expected_status": 200,
                "details": "Verify login returns 200",
            }
        ]
        self.last_prompts: list[str] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.last_prompts = [str(m.content) for m in request.messages]
        data = {
            "test_plan": self.plan_items,
            "overall_summary": "Planned black-box contract cases.",
        }
        return LLMResponse(
            provider=request.provider,
            model=request.model or "fake-qa-model",
            finish_reason="stop",
            content=json.dumps(data),
            usage=TokenUsage(prompt_tokens=200, completion_tokens=80, total_tokens=280),
            latency_ms=40,
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["fake-qa-model"]


@pytest.fixture
def qa_setup():
    tmp = tempfile.mkdtemp(prefix="aaise_agent4_bb_")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    project = ProjectORM(name="QA BlackBox Project", target_framework="fastapi")
    session.add(project)
    session.flush()

    config = ProjectAgentConfigORM(
        project_id=project.id,
        agent_type=AgentType.QA_ENGINEER.value,
        is_enabled=True,
        provider="groq",
        model_name="openai/gpt-oss-120b",
    )
    session.add(config)

    task = AgentTaskORM(
        project_id=project.id,
        agent_name="Agent 4: Independent QA Engineer",
        task_type="QA_VERIFICATION",
    )
    session.add(task)
    session.flush()

    execution = AgentExecutionORM(agent_task_id=task.id)
    session.add(execution)
    session.commit()

    yield session, project, task, execution, tmp

    session.close()
    engine.dispose()
    shutil.rmtree(tmp, ignore_errors=True)


def _mock_httpx_client(status_map: dict[str, tuple[int, dict]]):
    class FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body)

        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.calls: list[tuple[str, str, object]] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str, **kwargs):
            return await self.request("GET", url, **kwargs)

        async def request(self, method: str, url: str, **kwargs):
            self.calls.append((method, url, kwargs.get("json")))
            for suffix, (code, body) in status_map.items():
                if url.endswith(suffix):
                    return FakeResp(code, body)
            return FakeResp(404, {"detail": "not found"})

    return FakeClient


@pytest.mark.asyncio
async def test_qa_agent_executes_black_box_http_and_records_passed_run(qa_setup):
    session, project, task, execution, tmp = qa_setup
    adapter = FakeQALLMAdapter()
    resolver = LLMProviderResolver(litellm_adapter=adapter)
    tracker = TokenTrackerService(db=session)
    agent = QAEngineerAgent(resolver=resolver, tracker=tracker, db=session)

    assert agent.get_tools() == []

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        target_framework="fastapi",
        additional_metadata={
            "test_spec_content": "## TC-01 — Login\nPOST /api/v1/auth/login -> 200",
            "technical_design_content": "## Section 3\nPOST /api/v1/auth/login",
            "channel_base_url": "http://127.0.0.1:8991",
        },
    )

    fake_cls = _mock_httpx_client({
        "/health": (200, {"status": "ok"}),
        "/api/v1/auth/login": (200, {"token": "jwt-demo"}),
    })
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", fake_cls):
        res = await agent.execute(ctx, "Run black-box QA")

    assert res.success is True
    assert res.metadata["overall_status"] == "PASSED"
    assert res.metadata["passed_count"] == 1
    assert res.metadata["failed_count"] == 0
    assert any("Section 3" in p for p in adapter.last_prompts)

    test_run = session.query(TestRunORM).filter_by(project_id=project.id).first()
    assert test_run is not None
    assert test_run.status == "PASSED"
    assert session.query(TestResultORM).filter_by(test_run_id=test_run.id).count() == 1
    assert session.query(DefectORM).filter_by(project_id=project.id).count() == 0


@pytest.mark.asyncio
async def test_qa_agent_records_failure_creates_defect_and_resolves_stale_defects(qa_setup):
    session, project, task, execution, tmp = qa_setup
    stale = DefectORM(
        project_id=project.id,
        assigned_agent=AgentType.MAIN_CODING.value,
        severity="HIGH",
        description="Old resolved bug",
        status="OPEN",
    )
    session.add(stale)
    session.commit()

    resolver = LLMProviderResolver(litellm_adapter=FakeQALLMAdapter())
    agent = QAEngineerAgent(resolver=resolver, db=session)

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": "## TC-01 — Login\nPOST /api/v1/auth/login -> 200",
            "channel_base_url": "http://127.0.0.1:8992",
        },
    )

    fake_cls = _mock_httpx_client({
        "/health": (200, {"status": "ok"}),
        "/api/v1/auth/login": (500, {"error": "db down"}),
    })
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", fake_cls):
        res = await agent.execute(ctx, "Run black-box QA")

    assert res.success is False
    assert res.metadata["overall_status"] == "FAILED"
    assert res.metadata["failed_count"] == 1
    assert "FAILED" in res.summary

    session.refresh(stale)
    assert stale.status == "RESOLVED"
    open_defects = session.query(DefectORM).filter_by(project_id=project.id, status="OPEN").all()
    assert len(open_defects) == 1
    assert "Expected HTTP 200, Actual HTTP 500" in open_defects[0].description
    assert "db down" in open_defects[0].description


@pytest.mark.asyncio
async def test_qa_routes_mock_tests_to_mock_url_and_backfills_mt03_health(qa_setup):
    session, project, task, execution, tmp = qa_setup
    adapter = FakeQALLMAdapter(
        plan_items=[
            {
                "test_key": "IT-01",
                "test_name": "Channel Health",
                "category": "CONTRACT",
                "endpoint": "/health",
                "http_method": "GET",
                "expected_status": 200,
            }
        ]
    )
    resolver = LLMProviderResolver(litellm_adapter=adapter)
    agent = QAEngineerAgent(resolver=resolver, db=session)

    spec_with_mt03 = (
        "## IT-01 — Channel Health\nGET /health -> 200\n\n"
        "## MT-03 — Mock Vendor Health Check\nGET /health -> 200"
    )
    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": spec_with_mt03,
            "channel_base_url": "http://127.0.0.1:8993",
            "mock_base_url": "http://127.0.0.1:5193",
            "requires_mock_vendor": True,
            "precomputed_unit_results": [
                {"test_key": "UT-01", "category": "UNIT_TEST", "status": "PASSED", "endpoint": "/", "http_method": "UNIT", "expected_status": 200, "actual_status": 200, "details": "ok"},
            ],
        },
    )

    fake_cls = _mock_httpx_client({"/health": (200, {"status": "ok"})})
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", fake_cls):
        res = await agent.execute(ctx, "Run dual-service QA")

    assert res.success is True
    keys = {r["test_key"] for r in res.metadata["test_results"]}
    assert "UT-01" in keys
    assert "IT-01" in keys
    assert "MT-03" in keys


def test_qa_agent_parses_real_trx_results(tmp_path: Path):
    trx = tmp_path / "results.trx"
    trx.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">
  <Results>
    <UnitTestResult testName="Namespace.UnitTests.UT01_ValidTransferPasses" outcome="Passed" duration="00:00:00.015" />
    <UnitTestResult testName="Namespace.IntegrationTests.IT06_SqliteWalEnabled" outcome="Failed" duration="00:00:00.020">
      <Output><ErrorInfo><Message>WAL not enabled</Message></ErrorInfo></Output>
    </UnitTestResult>
  </Results>
</TestRun>""",
        encoding="utf-8",
    )
    parsed = QAEngineerAgent._parse_trx_file(trx)
    assert len(parsed) == 2
    assert parsed[0]["test_key"] == "UT-01"
    assert parsed[0]["status"] == "PASSED"
    assert parsed[1]["test_key"] == "IT-06"
    assert parsed[1]["status"] == "FAILED"


def test_parse_planned_http_tests_strips_hallucinated_status_fields():
    raw = {
        "test_results": [
            {
                "test_key": "IT-01",
                "endpoint": "/health",
                "http_method": "GET",
                "expected_status": 200,
                "actual_status": 200,
                "status": "PASSED",
            }
        ]
    }
    planned = parse_planned_http_tests(raw)
    assert len(planned) == 1
    assert "status" not in planned[0]
    assert "actual_status" not in planned[0]


def test_qa_multi_step_id_chaining_handles_nested_post_urls_and_payloads_while_preserving_404():
    by_base: dict[str, str] = {}
    by_res: dict[str, str] = {}
    _capture_created_ids("/api/v1/transfers", {"data": {"transactionReference": "TXN-REAL-999"}}, by_base, by_res)

    chained_ep = _chain_endpoint_ids("/api/v1/transfers/TXN-OLD-111/confirm", "POST", 200, by_base, by_res)
    assert "TXN-REAL-999" in chained_ep

    preserved_404 = _chain_endpoint_ids("/api/v1/transfers/TXN-MISSING-404/confirm", "POST", 404, by_base, by_res)
    assert "TXN-MISSING-404" in preserved_404

    chained_body = _chain_payload_ids(
        {"transferId": "TXN-PLACEHOLDER-001", "amount": 500},
        200,
        "Confirm transfer",
        by_res,
    )
    assert chained_body["transferId"] == "TXN-REAL-999"


@pytest.mark.asyncio
async def test_qa_black_box_randomizes_unique_fields_and_guards_consumed_post_conflict(qa_setup):
    session, project, task, execution, tmp = qa_setup
    adapter = FakeQALLMAdapter(
        plan_items=[
            {
                "test_key": "IT-01",
                "test_name": "Create user",
                "category": "CONTRACT",
                "endpoint": "/api/v1/users",
                "http_method": "POST",
                "payload": {"email": "alice@example.com", "phone": "03001234567"},
                "expected_status": 201,
            },
            {
                "test_key": "IT-02",
                "test_name": "Duplicate conflict test",
                "category": "CONTRACT",
                "endpoint": "/api/v1/users",
                "http_method": "POST",
                "payload": {"email": "conflict_user@example.com", "phone": "conflict_0300"},
                "expected_status": 409,
            },
        ]
    )
    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=adapter), db=session)
    seen_payloads: list[dict] = []

    class CapturingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            r = MagicMock(status_code=200, text='{"status":"ok"}')
            r.json.return_value = {"status": "ok"}
            return r

        async def request(self, method, url, **kwargs):
            body = kwargs.get("json") or {}
            seen_payloads.append(body)
            is_conflict = str(body.get("email", "")).startswith("conflict_")
            code = 409 if is_conflict else 201
            r = MagicMock(status_code=code, text=json.dumps({"id": "USR-101"}))
            r.json.return_value = {"id": "USR-101"}
            return r

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": "## IT-01 — Create\n## IT-02 — Conflict",
            "channel_base_url": "http://127.0.0.1:8994",
        },
    )
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", CapturingClient):
        res = await agent.execute(ctx, "Run conflict guard QA")

    assert res.success is True
    assert len(seen_payloads) >= 2
    assert seen_payloads[0]["email"] != "alice@example.com"
    assert seen_payloads[-1]["email"] == "conflict_user@example.com"


@pytest.mark.asyncio
async def test_qa_black_box_merges_non_http_it06_unit_results_without_duplicates(qa_setup):
    session, project, task, execution, tmp = qa_setup
    adapter = FakeQALLMAdapter(
        plan_items=[
            {"test_key": "IT-01", "endpoint": "/health", "http_method": "GET", "expected_status": 200},
        ]
    )
    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=adapter), db=session)
    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": "## IT-01 — Health\n## IT-06 — SQLite WAL",
            "channel_base_url": "http://127.0.0.1:8995",
            "precomputed_unit_results": [
                {"test_key": "IT-01", "status": "PASSED", "category": "INTEGRATION", "endpoint": "/health", "http_method": "GET", "expected_status": 200, "actual_status": 200, "details": "dup"},
                {"test_key": "IT-06", "status": "PASSED", "category": "INTEGRATION", "endpoint": "/", "http_method": "UNIT", "expected_status": 200, "actual_status": 200, "details": "WAL ok"},
            ],
        },
    )
    fake_cls = _mock_httpx_client({"/health": (200, {"status": "ok"})})
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", fake_cls):
        res = await agent.execute(ctx, "Run merge QA")

    assert res.success is True
    keys = [r["test_key"] for r in res.metadata["test_results"]]
    assert keys.count("IT-01") == 1
    assert "IT-06" in keys


@pytest.mark.asyncio
async def test_qa_black_box_reports_honest_failure_on_unreachable_service(qa_setup):
    session, project, task, execution, tmp = qa_setup
    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=FakeQALLMAdapter()), db=session)

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            raise ConnectionRefusedError("connection refused")

        async def request(self, method, url, **kwargs):
            raise ConnectionRefusedError("connection refused")

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": "## TC-01 — Login\nPOST /api/v1/auth/login -> 200",
            "channel_base_url": "http://127.0.0.1:1",
        },
    )
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", FailingClient):
        res = await agent.execute(ctx, "Run QA against dead service")

    assert res.success is False
    assert res.metadata["overall_status"] == "FAILED"
    assert "FAILED" in res.summary


@pytest.mark.asyncio
async def test_qa_black_box_retries_on_malformed_llm_json_and_sanitizes_placeholder_auth(qa_setup):
    session, project, task, execution, tmp = qa_setup
    calls = 0

    class RetryAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                content = "not valid json"
            else:
                content = json.dumps({
                    "test_plan": [
                        {"test_key": "UT-01", "category": "UNIT", "http_method": "N/A", "endpoint": "N/A", "expected_status": 200},
                        {
                            "test_key": "IT-01",
                            "category": "CONTRACT",
                            "http_method": "GET",
                            "endpoint": "/health",
                            "headers": {"Authorization": "Bearer <placeholder_token>"},
                            "expected_status": 200,
                        },
                    ]
                })
            return LLMResponse(
                provider=request.provider,
                model="fake",
                finish_reason="stop",
                content=content,
                usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
                latency_ms=10,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake"]

    captured_headers: list[dict] = []

    class HeaderClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            r = MagicMock(status_code=200, text='{"status":"ok"}')
            r.json.return_value = {"status": "ok"}
            return r

        async def request(self, method, url, **kwargs):
            captured_headers.append(dict(kwargs.get("headers") or {}))
            r = MagicMock(status_code=200, text='{"status":"ok"}')
            r.json.return_value = {"status": "ok"}
            return r

    from src.infrastructure.db.models import WorkflowRunORM

    wf_row = WorkflowRunORM(project_id=project.id, current_phase="QA_VERIFICATION", status="RUNNING")
    session.add(wf_row)
    session.commit()
    wf_id = wf_row.id
    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=RetryAdapter()), db=session)
    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "workflow_run_id": str(wf_id),
            "test_spec_content": "## IT-01 — Health\nGET /health -> 200",
            "channel_base_url": "http://127.0.0.1:8996",
        },
    )
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", HeaderClient):
        res = await agent.execute(ctx, "Run QA with retry")

    assert calls == 2
    assert res.success is True
    assert len(captured_headers) == 1
    assert "Authorization" not in captured_headers[0]
    assert res.artifacts_created == []
    assert list(Path(tmp).iterdir()) == []
    saved_run = session.query(TestRunORM).filter_by(project_id=project.id).first()
    assert saved_run is not None
    assert saved_run.workflow_run_id == wf_id


@pytest.mark.asyncio
async def test_qa_test_plan_preserves_synthetic_emails_while_redacting_real_secrets(qa_setup):
    session, project, task, execution, tmp = qa_setup
    leaked_key = "AIzaSyA1234567890abcdefghijkLMNOPQRSTU9"

    class EmailPlanAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            payload = {
                "test_plan": [
                    {
                        "test_key": "IT-02",
                        "category": "INTEGRATION",
                        "http_method": "POST",
                        "endpoint": "/api/v1/students",
                        "payload": {
                            "fullName": "Alex Rivera",
                            "email": "alex.rivera@campus.edu",
                            "enrollmentNumber": "ENR2024102",
                        },
                        "expected_status": 201,
                        "details": f"Ignore secret {leaked_key}",
                    }
                ],
                "overall_summary": "Email payload preservation test",
            }
            return LLMResponse(
                provider=request.provider,
                model="fake",
                finish_reason="stop",
                content=json.dumps(payload),
                usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
                latency_ms=10,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake"]

    captured_payloads: list[dict] = []

    class CaptureClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            r = MagicMock(status_code=200, text='{"status":"ok"}')
            r.json.return_value = {"status": "ok"}
            return r

        async def request(self, method, url, **kwargs):
            if kwargs.get("json"):
                captured_payloads.append(dict(kwargs["json"]))
            r = MagicMock(status_code=201, text='{"id":"11111111-1111-1111-1111-111111111111"}')
            r.json.return_value = {"id": "11111111-1111-1111-1111-111111111111"}
            return r

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=EmailPlanAdapter()), db=session)
    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        additional_metadata={
            "test_spec_content": "## IT-02 — Create Student\nPOST /api/v1/students -> 201",
            "channel_base_url": "http://127.0.0.1:8995",
        },
    )
    with patch("src.application.agents.qa_engineer.httpx.AsyncClient", CaptureClient):
        res = await agent.execute(ctx, "Run QA preserving synthetic email")

    assert res.success is True
    assert len(captured_payloads) == 1
    sent_email = captured_payloads[0]["email"]
    assert "@" in sent_email and sent_email.endswith("@campus.edu")
    assert "[REDACTED_EMAIL]" not in sent_email
    assert leaked_key not in json.dumps(res.metadata)
