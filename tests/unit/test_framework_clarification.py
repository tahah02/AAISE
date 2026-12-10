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

    # Multi-answer parsing
    assert detect_target_framework("Python, SQLite, Clean Architecture") == "PYTHON_FASTAPI"
    assert detect_target_framework("2, PostgreSQL, Layered") == "PYTHON_FASTAPI"
    assert detect_database_engine("2, PostgreSQL, Layered") == "PostgreSQL"
    assert detect_architecture_style("Python, SQLite, Clean Architecture") == "Clean / Hexagonal Architecture"

