import shutil
import tempfile
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.agents.doc_reviewer import DocumentationReviewerAgent
from src.application.orchestration.history_helper import fetch_conversation_history
from src.domain.enums import AgentType, LLMProvider
from src.infrastructure.db.models import (
    Base,
    ProjectORM,
    ProjectAgentConfigORM,
    AgentTaskORM,
    AgentExecutionORM,
    ConversationORM,
    MessageORM,
)
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage, LLMMessage


@pytest.fixture
def revision_setup():
    tmp_workspace = tempfile.mkdtemp(prefix="aaise_revision_test_")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    project = ProjectORM(
        name="Student API",
        target_framework="DOTNET_CSHARP",
        description="create a api student, using sqlite db, just add student. do not do anything else.",
    )
    session.add(project)
    session.flush()

    conv = ConversationORM(project_id=project.id, title="Main Chat")
    session.add(conv)
    session.flush()

    now = datetime.now(timezone.utc)
    m1 = MessageORM(
        conversation_id=conv.id,
        sender_type="user",
        content="create a api student, using sqlite db, just add student. do not do anything else.",
        created_date=now - timedelta(seconds=20),
    )
    m2 = MessageORM(
        conversation_id=conv.id,
        sender_type="agent1",
        content="Generated TDD with single endpoint: POST /api/v1/students.",
        created_date=now - timedelta(seconds=10),
    )
    session.add_all([m1, m2])
    session.commit()

    docs_dir = Path(tmp_workspace) / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    existing_tdd = docs_dir / "TECHNICAL_DESIGN.md"
    existing_tdd.write_text("# Previous TDD\n\n## Endpoints\n- POST /api/v1/students", encoding="utf-8")
    existing_test = docs_dir / "XUNIT_TEST_SPEC.md"
    existing_test.write_text("# Previous Test Spec\n\n## UT-01: Add Student", encoding="utf-8")

    config = ProjectAgentConfigORM(
        project_id=project.id,
        agent_type=AgentType.DOC_REVIEWER.value,
        provider=LLMProvider.GEMINI.value,
        model_name="capturing-model",
    )
    session.add(config)
    session.commit()

    resolver = LLMProviderResolver()
    tracker = TokenTrackerService(db=session)
    agent = DocumentationReviewerAgent(resolver=resolver, tracker=tracker, db=session)

    task = AgentTaskORM(project_id=project.id, agent_name="Agent 1", task_type="SPECIFICATION")
    session.add(task)
    session.flush()

    execution = AgentExecutionORM(agent_task_id=task.id)
    session.add(execution)
    session.commit()

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="DOTNET_CSHARP",
    )

    yield agent, context, session, tmp_workspace

    shutil.rmtree(tmp_workspace, ignore_errors=True)
    session.close()


def test_history_extraction_for_agent1_context(revision_setup):
    agent, context, session, _ = revision_setup

    # 1. Verify history extraction for the active project
    history = fetch_conversation_history(session, context.project_id, max_turns=6)
    assert len(history) == 2
    assert history[0].role == "user"
    assert "just add student" in history[0].content
    assert history[1].role == "assistant"
    assert "POST /api/v1/students" in history[1].content


def test_base_requirements_retrieval_and_preservation(revision_setup):
    agent, context, session, _ = revision_setup

    # 2. Verify base requirements are resolved from project description or earliest message
    proj = session.query(ProjectORM).filter_by(id=context.project_id).first()
    assert proj.description == "create a api student, using sqlite db, just add student. do not do anything else."

    first_msg = (
        session.query(MessageORM)
        .join(ConversationORM)
        .filter(ConversationORM.project_id == context.project_id, MessageORM.sender_type == "user")
        .order_by(MessageORM.created_date.asc())
        .first()
    )
    assert first_msg is not None
    assert "just add student. do not do anything else." in first_msg.content


def test_cumulative_revision_prompt_construction(revision_setup):
    agent, context, session, tmp_workspace = revision_setup

    existing_tdd_path = Path(tmp_workspace) / "docs" / "TECHNICAL_DESIGN.md"
    existing_tdd = existing_tdd_path.read_text(encoding="utf-8")
    assert "POST /api/v1/students" in existing_tdd

    original_req = context.project_id and session.query(ProjectORM).filter_by(id=context.project_id).first().description
    user_revision_input = "Requested Changes for SPECIFICATION:\ndo not create code, just give me system design"

    base_scope = (
        f"## Original Base Requirements (ABSOLUTE BOUNDARY & SOURCE OF TRUTH):\n{original_req}\n\n"
        if original_req
        else ""
    )
    tdd_user_content = (
        f"{base_scope}"
        f"## Current Technical Design on Disk:\n\n{existing_tdd}\n\n"
        f"## MANDATORY USER REVISION REQUEST & REQUIRED CORRECTIONS:\n\n{user_revision_input}\n\n"
        f"CRITICAL REVISION DIRECTIVES:\n"
        f"1. DO NOT invent or add new endpoints, entities, or CRUD actions beyond what was originally required in the Base Requirements above. Strictly preserve single-entity or constrained scopes.\n"
        f"2. Only apply the specific modifications requested in the User Revision Request above.\n"
        f"Update and expand docs/TECHNICAL_DESIGN.md to incorporate every single requested correction. Do NOT abbreviate."
    )

    assert "Original Base Requirements (ABSOLUTE BOUNDARY & SOURCE OF TRUTH)" in tdd_user_content
    assert "just add student. do not do anything else." in tdd_user_content
    assert "Current Technical Design on Disk" in tdd_user_content
    assert "POST /api/v1/students" in tdd_user_content
    assert "DO NOT invent or add new endpoints, entities, or CRUD actions beyond what was originally required" in tdd_user_content

    # Verify messages payload structure: System -> History Turns -> Cumulative User Prompt
    history = fetch_conversation_history(session, context.project_id, max_turns=6)
    messages = [
        LLMMessage(role="system", content=agent.get_system_prompt(context)),
        *history,
        LLMMessage(role="user", content=tdd_user_content),
    ]

    assert len(messages) == 4
    assert messages[0].role == "system"
    assert messages[1].role == "user"
    assert "just add student" in messages[1].content
    assert messages[2].role == "assistant"
    assert "POST /api/v1/students" in messages[2].content
    assert messages[3].role == "user"
    assert "CRITICAL REVISION DIRECTIVES" in messages[3].content


def _make_llm_response(content: str) -> LLMResponse:
    return LLMResponse(
        content=content,
        model="test",
        provider=LLMProvider.GEMINI,
        usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
        latency_ms=10.0,
        finish_reason="stop",
    )


@pytest.mark.asyncio
async def test_spec_critic_passed_skips_auto_repair(revision_setup):
    import json
    from unittest.mock import AsyncMock

    agent, context, _, tmp_workspace = revision_setup

    critic_json = json.dumps({
        "status": "PASSED",
        "score": 98,
        "checks": [
            {"name": "Endpoint & Scope Fidelity", "status": "PASSED", "detail": "All requested endpoints covered."},
            {"name": "Auth / Security Scope", "status": "PASSED", "detail": "No unwanted auth injected."},
        ],
        "critical_gaps": [],
        "tdd_fix_instructions": "",
        "test_spec_fix_instructions": "",
    })

    responses = [
        _make_llm_response("# Technical Design\nPOST /api/v1/beneficiaries"),
        _make_llm_response("# Test Spec\nIT-01 POST /api/v1/beneficiaries"),
        _make_llm_response(critic_json),
    ]
    agent.execute_llm = AsyncMock(side_effect=responses)

    res = await agent.execute(context, "Create a public API to add beneficiary using SQLite DB.")
    assert res.success is True
    assert agent.execute_llm.call_count == 3  # TDD + Test Spec + Critic (0 repair calls)
    review = res.metadata["spec_review"]
    assert review["status"] == "PASSED"
    assert review["score"] == 98
    assert review["auto_repaired"] is False
    assert "POST /api/v1/beneficiaries" in (Path(tmp_workspace) / "docs" / "TECHNICAL_DESIGN.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_spec_critic_issues_found_triggers_targeted_auto_repair(revision_setup):
    import json
    from unittest.mock import AsyncMock

    agent, context, _, tmp_workspace = revision_setup

    critic_json = json.dumps({
        "status": "ISSUES_FOUND",
        "score": 65,
        "checks": [
            {"name": "Auth / Security Scope", "status": "FAILED", "detail": "JWT auth injected despite public no-auth requirement."},
        ],
        "critical_gaps": ["Remove JWT authentication; prompt explicitly requires public API with no authentication."],
        "tdd_fix_instructions": "Remove all JWT Bearer and [Authorize] sections from TECHNICAL_DESIGN.md.",
        "test_spec_fix_instructions": "",
    })

    responses = [
        _make_llm_response("# Technical Design\nRequires JWT Bearer token"),
        _make_llm_response("# Test Spec\nIT-01 public access"),
        _make_llm_response(critic_json),
        _make_llm_response("# Technical Design\nPublic API — no authentication required"),
    ]
    agent.execute_llm = AsyncMock(side_effect=responses)

    res = await agent.execute(context, "Create a public API to add beneficiary (no authentication required).")
    assert res.success is True
    assert agent.execute_llm.call_count == 4  # TDD + Test Spec + Critic + 1 targeted TDD repair
    review = res.metadata["spec_review"]
    assert review["status"] == "AUTO_REPAIRED"
    assert review["auto_repaired"] is True
    assert review["repaired_targets"] == ["docs/TECHNICAL_DESIGN.md"]
    tdd_on_disk = (Path(tmp_workspace) / "docs" / "TECHNICAL_DESIGN.md").read_text(encoding="utf-8")
    assert "no authentication required" in tdd_on_disk
    assert "JWT Bearer" not in tdd_on_disk


@pytest.mark.asyncio
async def test_spec_critic_malformed_json_degrades_honestly_to_skipped(revision_setup):
    from unittest.mock import AsyncMock

    agent, context, _, _ = revision_setup

    responses = [
        _make_llm_response("# Technical Design\nPOST /api/v1/students"),
        _make_llm_response("# Test Spec\nUT-01 Add Student"),
        _make_llm_response("NOT VALID JSON AT ALL"),
    ]
    agent.execute_llm = AsyncMock(side_effect=responses)

    res = await agent.execute(context, "Create student API.")
    assert res.success is True
    assert agent.execute_llm.call_count == 3
    review = res.metadata["spec_review"]
    assert review["status"] == "SKIPPED"
    assert review["auto_repaired"] is False


@pytest.mark.asyncio
async def test_deterministic_audit_overrides_rubber_stamped_passed_on_route_mismatch(revision_setup):
    import json
    from unittest.mock import AsyncMock

    agent, context, _, tmp_workspace = revision_setup

    # Simulate lite LLM trying to rubber-stamp PASSED 100/100 despite POST /api/v1/halls missing in TDD
    rubber_stamp_json = json.dumps({
        "status": "PASSED",
        "score": 100,
        "checks": [
            {"name": "Endpoint & Scope Fidelity", "status": "PASSED", "detail": "Looks great."},
            {"name": "Data Model & Validation Rules", "status": "PASSED", "detail": "All good."},
            {"name": "TDD <-> Test Spec Alignment", "status": "PASSED", "detail": "1-to-1 match."},
        ],
        "critical_gaps": [],
        "tdd_fix_instructions": "",
        "test_spec_fix_instructions": "",
    })

    responses = [
        _make_llm_response("# Technical Design\n- GET /api/v1/halls\n- BR-01 enforced"),
        _make_llm_response("# Test Spec\n- IT-06: Send POST request to /api/v1/halls"),
        _make_llm_response(rubber_stamp_json),
        _make_llm_response("# Technical Design\n- GET /api/v1/halls\n- POST /api/v1/halls\n- BR-01 & BR-05 enforced"),
    ]
    agent.execute_llm = AsyncMock(side_effect=responses)

    res = await agent.execute(context, "HMS SRS with BR-01 and BR-05 overpayment rejection.")
    assert res.success is True
    assert agent.execute_llm.call_count == 4  # Deterministic override forced 1-shot TDD auto-repair!
    review = res.metadata["spec_review"]
    assert review["status"] == "AUTO_REPAIRED"
    assert review["auto_repaired"] is True
    assert review["score"] < 100
    assert any("POST /api/v1/halls" in g for g in review["critical_gaps"])
    assert any("BR-05" in g for g in review["critical_gaps"])
    tdd_on_disk = (Path(tmp_workspace) / "docs" / "TECHNICAL_DESIGN.md").read_text(encoding="utf-8")
    assert "POST /api/v1/halls" in tdd_on_disk
