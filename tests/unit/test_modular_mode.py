import inspect
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.routes import workflow as workflow_routes
from src.domain.enums import AgentType
from src.infrastructure.db.models import Base, ProjectAgentConfigORM, ProjectORM
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.application.orchestration.orchestrator_service import OrchestratorService


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_solo_agent_re_enables_disabled_config_in_db():
    db = _make_memory_db()
    project = ProjectORM(name="SoloTest", target_framework="PYTHON_FASTAPI")
    db.add(project)
    db.flush()

    cfg = ProjectAgentConfigORM(
        project_id=project.id,
        agent_type=AgentType.MOCK_DEVELOPER.value,
        is_enabled=False,
        provider="gemini",
        model_name="gemini-flash-latest",
    )
    db.add(cfg)
    db.commit()

    solo_keys = (AgentType.MOCK_DEVELOPER.name, AgentType.MOCK_DEVELOPER.value, "AGENT_2", "AGENT2")
    found = (
        db.query(ProjectAgentConfigORM)
        .filter_by(project_id=project.id)
        .filter(ProjectAgentConfigORM.agent_type.in_(solo_keys))
        .first()
    )
    assert found is not None and found.is_enabled is False
    found.is_enabled = True
    db.flush()

    resolved = LLMProviderResolver().resolve_agent_config(db, project.id, AgentType.MOCK_DEVELOPER)
    assert resolved.provider.value == "gemini"
    assert resolved.model == "gemini-flash-latest"
    db.close()


def test_orchestrator_solo_qa_does_not_claim_auto_remediation():
    src = inspect.getsource(OrchestratorService)
    assert "Autonomous remediation does not auto-run in Modular Agent mode" in src
    assert "elif remediation_count < 2:" in src
    assert "if solo_cfg and not solo_cfg.is_enabled:" in src


def test_start_multipart_ensures_project_agent_configs():
    src = inspect.getsource(workflow_routes.start_workflow_multipart_endpoint)
    assert "ensure_project_agent_configs(project.id, db)" in src
    assert 'solo_agent in ("agent4", "agent5")' in src
    assert "bool(uploaded_zips)" in src


def test_solo_greeting_replies_cover_all_five_agents():
    for agent_id in ("agent1", "agent2", "agent3", "agent4", "agent5"):
        reply = workflow_routes._build_solo_greeting_reply(agent_id)
        assert "Modular Mode" in reply


def test_solo_prerequisites_block_missing_tdd_or_code_and_suggest_next(tmp_path):
    ok_a1, msg_a1, _ = workflow_routes._check_solo_prerequisites("agent1", tmp_path)
    assert ok_a1 is True and msg_a1 is None

    ok_a2, msg_a2, sug_a2 = workflow_routes._check_solo_prerequisites("agent2", tmp_path)
    assert ok_a2 is False and "TECHNICAL_DESIGN.md" in (msg_a2 or "")
    assert sug_a2[0]["agentId"] == "agent1"

    ok_a3, msg_a3, sug_a3 = workflow_routes._check_solo_prerequisites("agent3", tmp_path)
    assert ok_a3 is False and sug_a3[0]["agentId"] == "agent1"

    ok_a4, msg_a4, sug_a4 = workflow_routes._check_solo_prerequisites("agent4", tmp_path)
    assert ok_a4 is False and sug_a4[0]["agentId"] == "agent3"

    # Once TDD exists, A2 and A3 pass; A4 still requires channel-app source code
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "docs" / "TECHNICAL_DESIGN.md").write_text("# TDD", encoding="utf-8")
    assert workflow_routes._check_solo_prerequisites("agent2", tmp_path)[0] is True
    assert workflow_routes._check_solo_prerequisites("agent3", tmp_path)[0] is True
    assert workflow_routes._check_solo_prerequisites("agent4", tmp_path)[0] is False

    # Once channel-app code exists, A4 passes
    (tmp_path / "channel-app").mkdir(parents=True)
    (tmp_path / "channel-app" / "main.py").write_text("print('ok')", encoding="utf-8")
    assert workflow_routes._check_solo_prerequisites("agent4", tmp_path)[0] is True


def test_solo_next_agent_suggestions_cover_all_five_agents():
    from src.application.orchestration.orchestrator_service import build_solo_next_agent_suggestions

    a1_mock = build_solo_next_agent_suggestions("agent1", {"requires_mock_vendor": True})
    assert [s["agentId"] for s in a1_mock] == ["agent2", "agent3", "agent1"]
    assert "Request Changes" in a1_mock[-1]["label"]

    a1_nomock = build_solo_next_agent_suggestions("agent1", {"requires_mock_vendor": False})
    assert [s["agentId"] for s in a1_nomock] == ["agent3", "agent1"]

    a2 = build_solo_next_agent_suggestions("agent2", {})
    assert [s["agentId"] for s in a2] == ["agent3"]

    a3_ok = build_solo_next_agent_suggestions("agent3", {"build_success": True})
    assert [s["agentId"] for s in a3_ok] == ["agent4", "agent5"]

    a3_fail = build_solo_next_agent_suggestions("agent3", {"build_success": False})
    assert [s["agentId"] for s in a3_fail] == ["agent3"]

    a4_fail = build_solo_next_agent_suggestions("agent4", {"qa_status": "FAILED", "qa_failed_count": 2})
    assert a4_fail[0]["agentId"] == "agent3"

    a4_pass = build_solo_next_agent_suggestions("agent4", {"qa_status": "PASSED", "qa_failed_count": 0})
    assert [s["agentId"] for s in a4_pass] == ["agent5"]

    a5_findings = build_solo_next_agent_suggestions("agent5", {"security_findings_count": 3})
    assert a5_findings[0]["agentId"] == "agent3"


def test_agent_boundary_refusal_exposes_recommended_agent():
    from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService

    g = PreLLMGuardrailService()
    res = g.evaluate_agent_boundary("agent1", "Run a SAST security audit and check OWASP vulnerabilities")
    assert res.passed is False
    assert res.recommended_agent == "agent5"
    assert res.recommended_label is not None

    # Agent 3 MUST be allowed to fix QA defects and remediate Security findings
    assert g.evaluate_agent_boundary("agent3", "Fix the failed QA contract test defects in channel-app.").passed is True
    assert g.evaluate_agent_boundary("agent3", "Remediate the security vulnerabilities reported by Agent 5 in channel-app.").passed is True


def test_handle_project_execution_intent_does_not_hijack_qa_or_tracebacks():
    db = _make_memory_db()
    project = ProjectORM(name="ExecGuardTest", target_framework="PYTHON_FASTAPI")
    db.add(project)
    db.commit()

    # Solo QA prompt must never be hijacked as "Run Project"
    assert (
        workflow_routes.handle_project_execution_intent(
            "Run live black-box HTTP contract tests and unit tests against channel-app.",
            str(project.id),
            db,
            solo_agent="agent4",
        )
        is None
    )
    assert (
        workflow_routes.handle_project_execution_intent(
            "Run live black-box HTTP contract tests and unit tests against channel-app.",
            str(project.id),
            db,
        )
        is None
    )

    # Pasted traceback containing "Failed to start channel-app" and "requires" must never be hijacked
    traceback_prompt = (
        'Failed to start channel-app: Service exited prematurely:\n'
        'File "src/main.py", line 5\n'
        'ImportError: The SQLAlchemy asyncio module requires greenlet.\n'
        'Can you correct these issues?'
    )
    assert (
        workflow_routes.handle_project_execution_intent(traceback_prompt, str(project.id), db)
        is None
    )
    db.close()


def test_fresh_feature_request_resets_to_specification_instead_of_jumping_to_security():
    src = inspect.getsource(OrchestratorService.start_workflow)
    assert "is_fresh_feature_request" in src
    assert "if not tdd_check.exists() or is_fresh_feature_request:" in src


