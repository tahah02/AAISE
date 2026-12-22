import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.routes.projects import (
    CreateProjectRequest,
    UpdateAgentConfigRequest,
    create_project,
    delete_project,
    get_default_agent_specs,
    update_project_agent_config,
)
from src.application.agents.qa_engineer import QAEngineerAgent
from src.domain.enums import LLMProvider, RepositoryType
from src.domain.workspace_utils import resolve_project_workspace
from src.infrastructure.db.models import Base, ProjectORM, SecurityScanORM, TestRunORM
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitOperationError, GitService
from src.ports.agent import AgentContext
from src.ports.llm_gateway import LLMResponse, TokenUsage


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_trusted_local_execution_enforces_shell_false_cwd_env_scrub_and_timeout(tmp_path: Path, monkeypatch) -> None:
    ws_root = tmp_path / "workspace"
    app_dir = ws_root / "demo" / "channel-app"
    app_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTopSecretMustBeScrubbed1234567890")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "bedrock-api-key-SecretMustBeScrubbed123456")

    pm = ProjectProcessManager(base_workspace_dir=str(ws_root))

    with pytest.raises(ValueError):
        pm.run_trusted_command("echo hi", cwd=app_dir)  # type: ignore[arg-type]

    with pytest.raises(PermissionError):
        pm.run_trusted_command([sys.executable, "-c", "print('escape')"], cwd=outside_dir)

    res = pm.run_trusted_command(
        [sys.executable, "-c", "import os; print(os.getenv('GEMINI_API_KEY', 'SCRUBBED')); print(os.getenv('AWS_BEARER_TOKEN_BEDROCK', 'SCRUBBED')); print(os.getenv('EXTRA_SECRET', 'SCRUBBED'))"],
        cwd=app_dir,
        timeout_seconds=10,
        extra_env={"EXTRA_SECRET": "must_be_scrubbed_too", "SAFE_FLAG": "ok"},
    )
    assert res.returncode == 0
    assert "AIzaSyTopSecretMustBeScrubbed" not in res.stdout
    assert "bedrock-api-key-SecretMustBeScrubbed" not in res.stdout
    assert "must_be_scrubbed_too" not in res.stdout
    assert res.stdout.strip().splitlines() == ["SCRUBBED", "SCRUBBED", "SCRUBBED"]

    with pytest.raises(subprocess.TimeoutExpired):
        pm.run_trusted_command([sys.executable, "-c", "import time; time.sleep(10)"], cwd=app_dir, timeout_seconds=1)


def test_mandatory_agents_locked_and_local_safety_controls_enforced(db_session, tmp_path: Path, monkeypatch) -> None:
    specs = {s["agent_type"]: s for s in get_default_agent_specs()}
    assert specs["AGENT_1"]["is_mandatory"] is True
    assert specs["AGENT_3"]["is_mandatory"] is True
    assert specs["AGENT_2"]["is_mandatory"] is False
    assert specs["AGENT_4"]["is_mandatory"] is False
    assert specs["AGENT_5"]["is_mandatory"] is False

    with pytest.raises(HTTPException) as exc1:
        create_project(CreateProjectRequest(name="Bad1", agent_toggles={"agent1": False}), db=db_session)
    assert exc1.value.status_code == 400

    with pytest.raises(HTTPException) as exc3:
        create_project(CreateProjectRequest(name="Bad3", agent_toggles={"agent3": False}), db=db_session)
    assert exc3.value.status_code == 400

    with pytest.raises(HTTPException) as exc_ssrf:
        create_project(CreateProjectRequest(name="BadRemote", git_remote_url="http://127.0.0.1:9000/repo.git"), db=db_session)
    assert exc_ssrf.value.status_code == 400

    with pytest.raises(HTTPException) as exc_trav:
        create_project(CreateProjectRequest(name="BadWs", custom_workspace_path="../escape"), db=db_session)
    assert exc_trav.value.status_code == 400

    ws_root = tmp_path / "allowed_ws_root"
    ws_root.mkdir()
    monkeypatch.setenv("AAISE_WORKSPACE_ROOT", str(ws_root))

    outside_ws = tmp_path / "outside_arbitrary_dir"
    outside_ws.mkdir()
    with pytest.raises(HTTPException) as exc_outside:
        create_project(CreateProjectRequest(name="OutsideWs", custom_workspace_path=str(outside_ws)), db=db_session)
    assert exc_outside.value.status_code == 400

    custom_ws = ws_root / "custom_proj_ws"
    created = create_project(
        CreateProjectRequest(name="GoodProj", custom_workspace_path=str(custom_ws)),
        db=db_session,
    )
    resolved = resolve_project_workspace(created.id, db=db_session, base_dir=tmp_path / "default_ws")
    assert resolved == custom_ws.resolve()

    with pytest.raises(HTTPException) as exc_disable:
        update_project_agent_config(
            created.id, "AGENT_1", UpdateAgentConfigRequest(is_enabled=False), db=db_session
        )
    assert exc_disable.value.status_code == 400

    with pytest.raises(HTTPException) as exc_disable3:
        update_project_agent_config(
            created.id, "AGENT_3", UpdateAgentConfigRequest(is_enabled=False), db=db_session
        )
    assert exc_disable3.value.status_code == 400

    # Delete confirmation must be unconditionally mandatory even if env var tries to disable it
    monkeypatch.setenv("AAISE_STRICT_DELETE_APPROVAL", "false")
    with pytest.raises(HTTPException) as exc_del:
        delete_project(created.id, confirm=False, db=db_session)
    assert exc_del.value.status_code == 403


@pytest.mark.asyncio
async def test_agent4_true_black_box_boundary_and_consistent_failure_summary(tmp_path: Path) -> None:
    agent = QAEngineerAgent(resolver=MagicMock(), git_service=MagicMock())
    assert agent.get_tools() == []
    assert not hasattr(agent, "git_service")
    assert not hasattr(agent, "_read_xunit_spec")
    assert not hasattr(agent, "_execute_cli_tests")

    # Even if a spec file exists on disk, Agent 4 must NOT read it directly
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "XUNIT_TEST_SPEC.md").write_text("## IT-01 — Secret File", encoding="utf-8")

    ctx_no_spec = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=str(tmp_path),
        additional_metadata={},
    )
    res_missing = await agent.execute(ctx_no_spec, "Run QA")
    assert res_missing.success is False
    assert "not supplied" in res_missing.summary.lower()

    # Contradictory LLM summary ("All contract tests passed") must NEVER override real FAILED execution
    agent.execute_llm = AsyncMock(
        return_value=LLMResponse(
            content='{"test_plan": [{"test_key": "IT-01", "http_method": "GET", "endpoint": "/health", "expected_status": 200}], "overall_summary": "All contract tests passed!"}',
            model="test-model",
            provider=LLMProvider.GEMINI,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
            finish_reason="stop",
            latency_ms=5.0,
        )
    )
    ctx_no_url = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=str(tmp_path),
        additional_metadata={"test_spec_content": "## IT-01 — Health\nGET /health -> 200"},
    )
    res_fail = await agent.execute(ctx_no_url, "Run QA")
    assert res_fail.success is False
    assert res_fail.metadata["overall_status"] == "FAILED"
    assert "all contract tests passed" not in res_fail.summary.lower()
    assert "FAILED" in res_fail.summary


def test_honest_git_worktrees_and_conditional_release_manifest(db_session, tmp_path: Path) -> None:
    proj = ProjectORM(name="GitProj", target_framework="PYTHON_FASTAPI", status="ACTIVE")
    db_session.add(proj)
    db_session.commit()

    git_svc = GitService(db=db_session, base_workspace_dir=str(tmp_path))

    # Uninitialized repo raises GitOperationError instead of silent no-op or FILE_SAVED
    with pytest.raises(GitOperationError):
        git_svc.create_branch(proj.id, RepositoryType.CHANNEL_APP, "feature/test")
    with pytest.raises(GitOperationError):
        git_svc.get_current_commit_hash(proj.id, RepositoryType.CHANNEL_APP)

    # Always initializes local Git repo even with no remote URL
    repo_dir = Path(git_svc.initialize_repository(proj.id, RepositoryType.CHANNEL_APP, "python"))
    assert (repo_dir / ".git").exists()
    sha = git_svc.get_current_commit_hash(proj.id, RepositoryType.CHANNEL_APP)
    assert len(sha) == 40

    # Real Git worktree lifecycle
    wt_path = git_svc.create_worktree(proj.id, RepositoryType.CHANNEL_APP, "feature/wt-test")
    assert Path(wt_path).exists()
    worktrees = git_svc.list_worktrees(proj.id, RepositoryType.CHANNEL_APP)
    assert len(worktrees) >= 2
    git_svc.remove_worktree(proj.id, RepositoryType.CHANNEL_APP, wt_path)
    assert not Path(wt_path).exists()

    # SSRF / file:// remote URLs rejected
    with pytest.raises(GitOperationError):
        git_svc.set_remote(proj.id, RepositoryType.CHANNEL_APP, "file:///etc/passwd")

    # Release manifest rejects missing build evidence or missing approver
    with pytest.raises(ValueError, match="build_status"):
        git_svc.create_release_manifest(proj.id, "v1.0.0", strict_evidence=True)

    # Release manifest rejects FAILED QA, FAILED Security, or stale evidence from a different workflow_run_id
    from src.infrastructure.db.models import WorkflowRunORM

    wf_old = WorkflowRunORM(project_id=proj.id, current_phase="COMPLETED", status="COMPLETED")
    wf_curr = WorkflowRunORM(project_id=proj.id, current_phase="RELEASE", status="RUNNING")
    db_session.add_all([wf_old, wf_curr])
    db_session.flush()

    failed_qa = TestRunORM(project_id=proj.id, workflow_run_id=wf_curr.id, execution_type="BLACK_BOX_CONTRACT", passed_count=1, failed_count=1, status="FAILED")
    stale_qa = TestRunORM(project_id=proj.id, workflow_run_id=wf_old.id, execution_type="BLACK_BOX_CONTRACT", passed_count=3, failed_count=0, status="PASSED")
    test_run = TestRunORM(project_id=proj.id, workflow_run_id=wf_curr.id, execution_type="BLACK_BOX_CONTRACT", passed_count=3, failed_count=0, status="PASSED")
    failed_sec = SecurityScanORM(project_id=proj.id, workflow_run_id=wf_curr.id, scanner_type="SAST", status="FAILED")
    stale_sec = SecurityScanORM(project_id=proj.id, workflow_run_id=wf_old.id, scanner_type="SAST", status="PASSED")
    sec_scan = SecurityScanORM(project_id=proj.id, workflow_run_id=wf_curr.id, scanner_type="SAST", status="PASSED")
    db_session.add_all([failed_qa, stale_qa, test_run, failed_sec, stale_sec, sec_scan])
    db_session.flush()

    with pytest.raises(ValueError, match="not PASSED"):
        git_svc.create_release_manifest(
            proj.id, "v1.0.0", test_run_id=failed_qa.id, security_scan_id=sec_scan.id, workflow_run_id=wf_curr.id,
            build_status="PASSED", build_evidence="build ok", approved_by="approval:1", strict_evidence=True,
        )
    with pytest.raises(ValueError, match="not current workflow"):
        git_svc.create_release_manifest(
            proj.id, "v1.0.0", test_run_id=stale_qa.id, security_scan_id=sec_scan.id, workflow_run_id=wf_curr.id,
            build_status="PASSED", build_evidence="build ok", approved_by="approval:1", strict_evidence=True,
        )
    with pytest.raises(ValueError, match="not PASSED"):
        git_svc.create_release_manifest(
            proj.id, "v1.0.0", test_run_id=test_run.id, security_scan_id=failed_sec.id, workflow_run_id=wf_curr.id,
            build_status="PASSED", build_evidence="build ok", approved_by="approval:1", strict_evidence=True,
        )
    with pytest.raises(ValueError, match="not current workflow"):
        git_svc.create_release_manifest(
            proj.id, "v1.0.0", test_run_id=test_run.id, security_scan_id=stale_sec.id, workflow_run_id=wf_curr.id,
            build_status="PASSED", build_evidence="build ok", approved_by="approval:1", strict_evidence=True,
        )

    manifest = git_svc.create_release_manifest(
        project_id=proj.id,
        release_tag="v1.0.0",
        test_run_id=test_run.id,
        security_scan_id=sec_scan.id,
        workflow_run_id=wf_curr.id,
        build_status="PASSED",
        build_evidence="pytest 3 passed; dotnet build 0 errors",
        qa_status="PASSED",
        security_status="PASSED",
        approved_by="approval:1:SECURITY_AUDIT",
        strict_evidence=True,
    )
    assert manifest.channel_commit_hash == sha
    assert manifest.build_status == "PASSED"
    assert manifest.build_evidence == "pytest 3 passed; dotnet build 0 errors"
    assert manifest.test_run_id == test_run.id
    assert manifest.security_scan_id == sec_scan.id
    assert manifest.approved_by == "approval:1:SECURITY_AUDIT"

    # Disabled QA/Security requires explicit SKIPPED + bypass_reason + approver
    manifest_skipped = git_svc.create_release_manifest(
        project_id=proj.id,
        release_tag="v1.0.1",
        build_status="PASSED",
        build_evidence="build verified",
        qa_enabled=False,
        qa_status="SKIPPED (MANUAL_QA_ELECTED)",
        qa_bypass_reason="Rapid local prototype",
        security_enabled=False,
        security_status="SKIPPED (SECURITY_BYPASSED_BY_CONFIG)",
        security_bypass_reason="Local offline experiment",
        approved_by="local-reviewer",
        strict_evidence=True,
    )
    assert manifest_skipped.qa_status.startswith("SKIPPED")
    assert manifest_skipped.qa_bypass_reason == "Rapid local prototype"
    assert manifest_skipped.security_status.startswith("SKIPPED")
    assert manifest_skipped.security_bypass_reason == "Local offline experiment"


def test_alembic_migration_enforces_workflow_run_foreign_keys_in_sqlite(tmp_path: Path) -> None:
    import sqlite3

    from alembic.config import Config

    from alembic import command

    db_path = tmp_path / "alembic_fk_verify.db"
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    command.upgrade(alembic_cfg, "head")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON")

        tr_fks = conn.execute("PRAGMA foreign_key_list(test_runs)").fetchall()
        ss_fks = conn.execute("PRAGMA foreign_key_list(security_scans)").fetchall()
        assert any(row[2] == "workflow_runs" and row[3] == "workflow_run_id" and row[4] == "id" for row in tr_fks)
        assert any(row[2] == "workflow_runs" and row[3] == "workflow_run_id" and row[4] == "id" for row in ss_fks)

        proj_id = uuid.uuid4().hex
        now = "2026-12-18 00:00:00"
        conn.execute(
            "INSERT INTO projects (id, name, target_framework, status, created_date, created_by, updated_date, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (proj_id, "FKTest", "fastapi", "ACTIVE", now, "system", now, "system"),
        )
        conn.commit()

        bad_wf_id = uuid.uuid4().hex
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO test_runs (id, project_id, workflow_run_id, execution_type, passed_count, failed_count, status, executed_at, created_date, created_by, updated_date, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, proj_id, bad_wf_id, "BLACK_BOX_CONTRACT", 1, 0, "PASSED", now, now, "system", now, "system"),
            )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO security_scans (id, project_id, workflow_run_id, scanner_type, status, scanned_at, created_date, created_by, updated_date, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, proj_id, bad_wf_id, "SAST", "PASSED", now, now, "system", now, "system"),
            )
    finally:
        conn.close()

    command.downgrade(alembic_cfg, "d4f8a2e91b03")
    conn = sqlite3.connect(str(db_path))
    try:
        tr_cols = {row[1] for row in conn.execute("PRAGMA table_info(test_runs)").fetchall()}
        ss_cols = {row[1] for row in conn.execute("PRAGMA table_info(security_scans)").fetchall()}
        assert "workflow_run_id" not in tr_cols
        assert "workflow_run_id" not in ss_cols
    finally:
        conn.close()

    command.upgrade(alembic_cfg, "head")

