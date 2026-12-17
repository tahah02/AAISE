import pytest
import uuid
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.infrastructure.db.models import Base, ProjectORM, ConversationORM, MessageORM
from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService
from src.api.routes.workflow import (
    detect_target_framework,
    is_clarification_required,
    check_is_answering_clarification,
    is_qa_explanation_query,
    FRAMEWORK_CLARIFICATION_PROMPT,
)


def test_detect_target_framework_unspecified():
    res = detect_target_framework("create a api strudent, with nth tier architerue , using sqllite db , just add student.")
    assert res is None


def test_detect_target_framework_explicit():
    assert detect_target_framework("create a student api in python with fastapi") == "PYTHON_FASTAPI"
    assert detect_target_framework("build dotnet csharp microservice") == "DOTNET_CSHARP"
    assert detect_target_framework("create nextjs typescript frontend") == "TYPESCRIPT_NEXTJS"


def test_detect_target_framework_clarification_choices():
    assert detect_target_framework("1") == "DOTNET_CSHARP"
    assert detect_target_framework("option 1") == "DOTNET_CSHARP"
    assert detect_target_framework(".net") == "DOTNET_CSHARP"
    assert detect_target_framework(".NET(C#)") == "DOTNET_CSHARP"
    assert detect_target_framework(".net(c#)") == "DOTNET_CSHARP"
    assert detect_target_framework("c#") == "DOTNET_CSHARP"
    assert detect_target_framework("2") == "PYTHON_FASTAPI"
    assert detect_target_framework("option 2") == "PYTHON_FASTAPI"
    assert detect_target_framework("python") == "PYTHON_FASTAPI"
    assert detect_target_framework("3") == "TYPESCRIPT_NEXTJS"
    assert detect_target_framework("typescript") == "TYPESCRIPT_NEXTJS"


def test_guardrail_allows_framework_choices():
    g = PreLLMGuardrailService.get_instance()
    for choice in [".NET(C#)", ".net", "c#", "dotnet", "python", "fastapi", "typescript"]:
        res = g.evaluate(choice, project_name="STUDENT CRUD")
        assert res.passed is True, f"Failed for {choice}: {res.rejection_category}"


def test_is_clarification_required_logic():
    assert not is_clarification_required(None, "PYTHON_FASTAPI")
    assert is_clarification_required(None, None)


def test_is_clarification_required_ignores_git_and_readme_placeholders(tmp_path, monkeypatch):
    proj = ProjectORM(
        id=uuid.uuid4(),
        name="Student Management System",
        target_framework="PYTHON_FASTAPI",
        status="ACTIVE",
    )
    ws = tmp_path / "Student_Management_System"
    channel_app = ws / "channel-app"
    (channel_app / ".git").mkdir(parents=True)
    (channel_app / "README.md").write_text("# channel-app\n", encoding="utf-8")
    (channel_app / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")

    monkeypatch.setattr(
        "src.domain.workspace_utils.resolve_project_workspace",
        lambda project_id, project_name=None, db=None, base_dir="./workspace": ws,
    )

    assert is_clarification_required(proj, None) is True

    (channel_app / "main.py").write_text("from fastapi import FastAPI\n", encoding="utf-8")
    assert is_clarification_required(proj, None) is False


def test_check_is_answering_clarification_flow():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    proj_id = uuid.uuid4()
    proj = ProjectORM(id=proj_id, name="Student CRUD", target_framework="DOTNET_CSHARP", status="ACTIVE")
    session.add(proj)

    conv_id = uuid.uuid4()
    conv = ConversationORM(id=conv_id, project_id=proj_id, title="Chat")
    session.add(conv)

    msg_user = MessageORM(
        conversation_id=conv_id,
        sender_type="user",
        content="create a api strudent, with nth tier architerue , using sqllite db , just add student.",
    )
    msg_asst = MessageORM(
        conversation_id=conv_id,
        sender_type="assistant",
        content=FRAMEWORK_CLARIFICATION_PROMPT,
    )
    session.add_all([msg_user, msg_asst])
    session.commit()

    # User replies with ".NET(C#)"
    is_answering, restored_req, ans_fw = check_is_answering_clarification(session, proj, ".NET(C#)")

    assert is_answering is True
    assert ans_fw == "DOTNET_CSHARP"
    assert proj.target_framework == "DOTNET_CSHARP"
    assert "create a api strudent" in restored_req
    assert "[Target Framework: DOTNET_CSHARP]" in restored_req


def test_qa_retest_not_treated_as_doc_inquiry():
    assert not is_qa_explanation_query("Can you retest again with QA?")
    assert not is_qa_explanation_query("run qa")
    assert not is_qa_explanation_query("please retest")


def test_natural_start_working_build_commands_route_to_workflow():
    from src.application.routing.intent_classifier import is_explicit_build_command

    for phrase in (
        "This is the requirement document can you start working on this",
        "This is the requirement document can you start working on this?",
        "can you start working on this",
        "okay now can you build this for me?",
        "could you implement this?",
        "please work on this SRS",
        "let's get started with this project",
        "shuru karo",
    ):
        assert not is_qa_explanation_query(phrase), f"Should not be Q&A: {phrase}"
        assert is_explicit_build_command(phrase), f"Should be build command: {phrase}"

    # Pure explanation queries remain Q&A
    for q in (
        "Can you explain point 5 of the SRS?",
        "Can you explain how the build works?",
        "What does this requirement mean?",
    ):
        assert is_qa_explanation_query(q), f"Should be Q&A: {q}"
        assert not is_explicit_build_command(q), f"Should not be build command: {q}"


def test_word_boundary_framework_detection_prevents_trails_rails_false_positive():
    # "trails" / "guardrails" / "expression" / "reaction" must NOT trigger RUBY_RAILS or TYPESCRIPT_NEXTJS
    hms_srs_excerpt = (
        "Wedding & Banquet Hall Management System SRS. Technology stack, schema and API design are deferred "
        "to the design phase. Financial records must preserve audit trails and guardrails. "
        "No user reaction or regular expression engine is specified."
    )
    assert detect_target_framework(hms_srs_excerpt) is None
    assert detect_target_framework("Build this using Ruby on Rails and RSpec") == "RUBY_RAILS"


def test_dynamic_clarification_prompt_asks_only_missing_decisions():
    from src.application.routing.intent_classifier import (
        build_clarification_prompt,
        detect_database_engine,
        detect_architecture_style,
    )

    # All 3 missing (like HMS SRS)
    srs_missing_all = "Hall management system. Technology stack and schema are deferred to design phase."
    prompt_all = build_clarification_prompt(srs_missing_all, None)
    assert "Tech Stack Selection Required" in prompt_all
    assert "Target Tech Stack" in prompt_all
    assert "Database Engine" in prompt_all
    assert "Architecture Style" in prompt_all

    # DB and Architecture already specified — should ONLY ask for Tech Stack
    prompt_only_stack = build_clarification_prompt(
        "Create a monolithic API to add beneficiary using SQLite DB.",
        None,
    )
    assert "Target Tech Stack" in prompt_only_stack
    assert "Database Engine" not in prompt_only_stack
    assert "Architecture Style" not in prompt_only_stack

    # Multi-answer parsing (including separate Backend + Frontend stack choices)
    from src.application.routing.intent_classifier import detect_frontend_framework

    assert detect_target_framework("Python, SQLite, Clean Architecture") == "PYTHON_FASTAPI"
    assert detect_target_framework("2, PostgreSQL, Layered") == "PYTHON_FASTAPI"
    assert detect_target_framework("Backend: Python (FastAPI), Frontend: Next.js (React), SQLite, Monolithic / Layered") == "PYTHON_FASTAPI"
    assert detect_frontend_framework("Backend: Python (FastAPI), Frontend: Next.js (React), SQLite, Monolithic / Layered") == "Next.js (React)"
    assert detect_frontend_framework("Backend: .NET (C#), Frontend: None (API Only), SQLite") is None
    assert detect_database_engine("2, PostgreSQL, Layered") == "PostgreSQL"
    assert detect_architecture_style("Python, SQLite, Clean Architecture") == "Clean / Hexagonal Architecture"


@pytest.mark.asyncio
async def test_hybrid_semantic_intent_router_shortcuts_llm_and_fallback():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from src.application.routing.intent_classifier import classify_user_intent_semantic

    fake_adapter = SimpleNamespace(complete=AsyncMock(return_value=SimpleNamespace(content="QA_REVIEW")))
    fake_resolver = SimpleNamespace(
        resolve_agent_config=lambda **kwargs: SimpleNamespace(
            provider="gemini",
            model="gemini-flash-lite-latest",
            fallback_provider="gemini",
            fallback_model="gemini-flash-latest",
            adapter=fake_adapter,
        )
    )

    # 1. Zero-token shortcuts never call LLM
    assert await classify_user_intent_semantic("Hi", has_attached_files=False, resolver=fake_resolver) == "GREETING"
    assert await classify_user_intent_semantic("approve", has_attached_files=False, resolver=fake_resolver) == "BUILD_WORKFLOW"
    assert fake_adapter.complete.call_count == 0

    # 2. Natural-language proposal review routes to QA_REVIEW via tiny LLM call
    verdict = await classify_user_intent_semantic(
        "This is the proposal can you let me know if this is good to go?",
        has_attached_files=True,
        resolver=fake_resolver,
    )
    assert verdict == "QA_REVIEW"
    assert fake_adapter.complete.call_count == 1

    # 3. LLM error gracefully falls back to deterministic heuristics without crashing
    failing_adapter = SimpleNamespace(complete=AsyncMock(side_effect=RuntimeError("503 unavailable")))
    failing_resolver = SimpleNamespace(
        resolve_agent_config=lambda **kwargs: SimpleNamespace(
            provider="gemini",
            model="gemini-flash-lite-latest",
            fallback_provider="gemini",
            fallback_model="gemini-flash-latest",
            adapter=failing_adapter,
        )
    )
    assert await classify_user_intent_semantic(
        "This is the proposal can you let me know if this is good to go?",
        has_attached_files=True,
        resolver=failing_resolver,
    ) == "QA_REVIEW"
    assert await classify_user_intent_semantic(
        "start working on this SRS",
        has_attached_files=True,
        resolver=failing_resolver,
    ) == "BUILD_WORKFLOW"

    # 4. Verify target_agent & Roman Urdu action guidance are passed cleanly to the LLM router
    captured_reqs = []

    async def _capture_complete(req):
        captured_reqs.append(req)
        return SimpleNamespace(content="BUILD_WORKFLOW")

    capturing_resolver = SimpleNamespace(
        resolve_agent_config=lambda **kwargs: SimpleNamespace(
            provider="gemini",
            model="gemini-flash-lite-latest",
            fallback_provider="gemini",
            fallback_model="gemini-flash-latest",
            adapter=SimpleNamespace(complete=_capture_complete),
        )
    )
    verdict_urdu = await classify_user_intent_semantic(
        "Chalo code kr k dedo",
        has_attached_files=False,
        resolver=capturing_resolver,
        target_agent="agent3",
    )
    assert verdict_urdu == "BUILD_WORKFLOW"
    assert len(captured_reqs) == 1
    assert "Roman Urdu" in captured_reqs[0].messages[0].content
    assert "Active Agent Mode: agent3" in captured_reqs[0].messages[1].content

