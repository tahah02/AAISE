from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from scripts.run_demo_samples import export_clean_tree
from src.application.agents.main_coder import MainCodingAgent
from src.application.agents.mock_developer import MockVendorDeveloperAgent
from src.application.orchestration.orchestrator_service import OrchestratorService
from src.domain.enums import AgentType, RepositoryType
from src.infrastructure.db.models import (
    Base,
    DefectORM,
    GitReleaseManifestORM,
    HumanApprovalORM,
    ProjectAgentConfigORM,
    ProjectORM,
    SecurityScanORM,
    TestRunORM,
    TokenUsageORM,
    WorkflowCheckpointORM,
    WorkflowRunORM,
)
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from tests.cassettes.cassette_gateway import CassetteLLMGateway

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLES_ROOT = REPO_ROOT / "samples"

CASSETTE_01 = SAMPLES_ROOT / "01-simple-crud-api" / "evidence" / "llm_transcript.json"
CASSETTE_02 = SAMPLES_ROOT / "02-vendor-integration-api" / "evidence" / "llm_transcript.json"
CASSETTE_03 = SAMPLES_ROOT / "03-brownfield-patch" / "evidence" / "llm_transcript.json"


def _make_isolated_env(
    cassette_path: Path,
    *,
    strict_order: bool = False,
    response_overrides: dict[str, list[str]] | None = None,
    repeat_last_on_exhaust: bool = False,
) -> tuple[
    Session,
    Any,
    GitService,
    LLMProviderResolver,
    TokenTrackerService,
    CassetteLLMGateway,
    Path,
]:
    tmp = Path(tempfile.mkdtemp(prefix="aaise_cassette_"))
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn: Any, _rec: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)()
    gateway = CassetteLLMGateway(
        cassette_path,
        strict_order=strict_order,
        response_overrides=response_overrides,
        repeat_last_on_exhaust=repeat_last_on_exhaust,
    )
    resolver = LLMProviderResolver(litellm_adapter=gateway, ollama_adapter=gateway)
    git_service = GitService(db=session, base_workspace_dir=str(tmp))
    tracker = TokenTrackerService(db=session)
    return session, engine, git_service, resolver, tracker, gateway, tmp


def _create_project(
    session: Session,
    name: str,
    *,
    enable_mock: bool = False,
    enable_qa: bool = True,
    enable_security: bool = True,
) -> ProjectORM:
    project = ProjectORM(name=name, target_framework="DOTNET_CSHARP")
    session.add(project)
    session.flush()
    for agent_enum in AgentType:
        enabled = True
        if agent_enum == AgentType.MOCK_DEVELOPER:
            enabled = enable_mock
        elif agent_enum == AgentType.QA_ENGINEER:
            enabled = enable_qa
        elif agent_enum == AgentType.SECURITY_REVIEWER:
            enabled = enable_security
        session.add(
            ProjectAgentConfigORM(
                project_id=project.id,
                agent_type=agent_enum.value,
                is_enabled=enabled,
                provider="gemini",
                model_name="gemini-3.5-flash-lite",
            )
        )
    session.commit()
    return project


def _patch_dotnet_runtime(
    monkeypatch: pytest.MonkeyPatch,
    *,
    channel_build_results: list[tuple[bool, str]],
    mock_build_results: list[tuple[bool, str]] | None = None,
) -> dict[str, int]:
    counters = {"channel_builds": 0, "mock_builds": 0}

    def fake_channel_build(self: Any, repo_path: str, fw: str) -> tuple[bool, str]:
        idx = min(counters["channel_builds"], len(channel_build_results) - 1)
        counters["channel_builds"] += 1
        return channel_build_results[idx]

    mock_seq = mock_build_results or [(True, "Mock build succeeded. 0 Error(s).")]

    def fake_mock_build(self: Any, repo_path: str, fw: str) -> tuple[bool, str]:
        idx = min(counters["mock_builds"], len(mock_seq) - 1)
        counters["mock_builds"] += 1
        return mock_seq[idx]

    async def fake_mock_swagger(self: Any, repo_path: str, fw: str) -> tuple[bool, str]:
        return True, "Swagger /swagger/v1/swagger.json reachable."

    def fake_run_trusted(repo_path: str, cmd: list[str], *a: Any, **kw: Any):
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(MainCodingAgent, "_execute_build_verification", fake_channel_build)
    monkeypatch.setattr(
        MainCodingAgent,
        "_execute_unit_test_regression_check",
        lambda self, repo_path, fw: (True, "Passed! - Failed: 0, Passed: 12"),
    )
    monkeypatch.setattr(MainCodingAgent, "_run_trusted", staticmethod(fake_run_trusted))
    monkeypatch.setattr(MockVendorDeveloperAgent, "_verify_mock_build_and_tests", fake_mock_build)
    monkeypatch.setattr(MockVendorDeveloperAgent, "_verify_mock_live_swagger", fake_mock_swagger)
    monkeypatch.setattr(MockVendorDeveloperAgent, "_run_trusted", staticmethod(fake_run_trusted))
    monkeypatch.setattr(
        ProjectProcessManager,
        "start_project",
        lambda self, project_id, framework, subsystem="channel-app": {
            "status": "RUNNING",
            "info": {"port": 5002 if subsystem == "mock-vendor-api" else 5001},
        },
    )
    monkeypatch.setattr(
        ProjectProcessManager,
        "stop_project",
        lambda self, project_id, subsystem=None: None,
    )
    return counters


class _ReplayHTTPClient:
    """Deterministic HTTP mock serving recorded black-box QA responses without host sockets."""

    def __init__(self, status_script: list[int] | None = None, **kwargs: Any) -> None:
        self._script = status_script

    async def __aenter__(self) -> _ReplayHTTPClient:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    async def get(self, url: str, **kwargs: Any) -> MagicMock:
        r = MagicMock(status_code=200, text='{"status":"healthy"}')
        r.json.return_value = {"status": "healthy"}
        return r

    async def request(self, method: str, url: str, **kwargs: Any) -> MagicMock:
        if self._script is not None and self._script:
            code = self._script.pop(0)
        else:
            code = _infer_http_status(method, url, kwargs.get("json"))
        body = (
            '{"id":"11111111-1111-1111-1111-111111111111","status":"ok"}'
            if code in (200, 201)
            else '{"status":' + str(code) + ',"title":"Error"}'
        )
        r = MagicMock(status_code=code, text=body)
        r.json.return_value = json.loads(body)
        return r


def _infer_http_status(method: str, url: str, body: Any) -> int:
    low = url.lower()
    if low.endswith("/health"):
        return 200
    if "00000000-0000-0000-0000-000000000000" in low:
        return 404
    if method == "POST" and "/vendor/v1/accounts/verify" in low:
        acct = str((body or {}).get("accountNumber", ""))
        return 404 if acct.upper().startswith("INVALID") or len(acct) < 8 else 200
    if method == "POST" and "/api/v1/students" in low:
        if not isinstance(body, dict) or not body.get("email") or "@" not in str(body.get("email")):
            return 400
        if str(body.get("fullName", "")).strip() == "" or len(str(body.get("fullName", ""))) < 2:
            return 400
        return 201
    if method == "POST" and "/api/v1/beneficiaries" in low:
        if not isinstance(body, dict) or not str(body.get("nickname", "")).strip():
            return 400
        acct = str(body.get("accountNumber", ""))
        if acct.upper().startswith("INVALID"):
            return 404
        if len(acct) < 8:
            return 422
        return 201
    return 200


async def _approve_to_completion(
    service: OrchestratorService,
    session: Session,
    project_id: Any,
    initial_state: dict[str, Any],
    *,
    max_steps: int = 10,
) -> dict[str, Any]:
    state = initial_state
    terminal = {"COMPLETED", "FAILED", "CANCELLED", "RELEASE_BLOCKED"}
    for _ in range(max_steps):
        if state.get("is_completed"):
            break
        run_row = (
            session.query(WorkflowRunORM)
            .filter_by(project_id=project_id)
            .order_by(WorkflowRunORM.created_at.desc())
            .first()
        )
        if run_row and run_row.status in terminal:
            break
        pending = (
            session.query(HumanApprovalORM)
            .filter_by(status="PENDING")
            .order_by(HumanApprovalORM.requested_at.desc())
            .first()
        )
        if not pending:
            break
        service.approval_engine.resolve_approval(pending.id, approved=True)
        session.commit()
        state = await service.start_workflow(project_id=project_id, user_requirement="approved")
    return state


@pytest.mark.asyncio
async def test_cassette_sample01_standalone_crud_full_pipeline(monkeypatch: pytest.MonkeyPatch):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=True
    )
    try:
        project = _create_project(session, "Sample 01 Cassette CRUD", enable_mock=False)
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[
                (False, "CS0246: missing namespace on attempt 1"),
                (True, "Build succeeded. 0 Warning(s), 0 Error(s)."),
            ],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )

        # Track duplicate POST to return authentic 409 on conflict test
        seen_emails: set[str] = set()

        class StudentCRUDClient(_ReplayHTTPClient):
            async def request(self, method: str, url: str, **kwargs: Any) -> MagicMock:
                body = kwargs.get("json")
                if (
                    method == "POST"
                    and "/api/v1/students" in url.lower()
                    and isinstance(body, dict)
                ):
                    email = str(body.get("email") or "")
                    if email and "@" in email and email in seen_emails:
                        r = MagicMock(status_code=409, text='{"status":409,"title":"Conflict"}')
                        r.json.return_value = {"status": 409}
                        return r
                    if email and "@" in email and len(str(body.get("fullName", ""))) >= 2:
                        seen_emails.add(email)
                return await super().request(method, url, **kwargs)

        with patch("src.application.agents.qa_engineer.httpx.AsyncClient", StudentCRUDClient):
            s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
            assert s0["spec_approved"] is False
            final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        assert final["current_phase"] == "COMPLETED"
        assert final["qa_status"] == "PASSED"
        assert final["security_status"] == "PASSED"
        assert len(gateway.played_calls) == 7

        channel_repo = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
        assert (channel_repo / "Controllers" / "StudentsController.cs").exists()
        assert (channel_repo / "Program.cs").exists()

        manifest = session.query(GitReleaseManifestORM).filter_by(project_id=project.id).first()
        assert manifest is not None
        assert len(manifest.channel_commit_hash) == 40
        assert manifest.mock_commit_hash is None
        assert manifest.qa_status == "PASSED"
        assert manifest.security_status == "PASSED"
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_sample02_five_agent_vendor_integration_full_pipeline(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_02, strict_order=False, repeat_last_on_exhaust=True
    )
    try:
        project = _create_project(session, "Sample 02 Cassette Vendor", enable_mock=True)
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[
                (False, "CS1061 on attempt 1"),
                (False, "CS0103 on attempt 2"),
                (True, "Build succeeded. 0 Error(s)."),
            ],
            mock_build_results=[
                (False, "Mock compile error attempt 1"),
                (True, "Mock build succeeded. 0 Error(s)."),
            ],
        )
        brd = (SAMPLES_ROOT / "02-vendor-integration-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )

        seen_accts: set[str] = set()

        class VendorHTTPClient(_ReplayHTTPClient):
            async def request(self, method: str, url: str, **kwargs: Any) -> MagicMock:
                body = kwargs.get("json")
                if (
                    method == "POST"
                    and "/api/v1/beneficiaries" in url.lower()
                    and isinstance(body, dict)
                ):
                    acct = str(body.get("accountNumber") or "")
                    nick = str(body.get("nickname") or "").strip()
                    if not nick or "extraKey" in body:
                        r = MagicMock(status_code=400, text='{"status":400}')
                        r.json.return_value = {"status": 400}
                        return r
                    if acct.upper().startswith("INVALID"):
                        r = MagicMock(status_code=404, text='{"status":404}')
                        r.json.return_value = {"status": 404}
                        return r
                    if len(acct) < 8 or "999999" in acct:
                        r = MagicMock(status_code=422, text='{"status":422}')
                        r.json.return_value = {"status": 422}
                        return r
                    if acct in seen_accts:
                        r = MagicMock(status_code=409, text='{"status":409}')
                        r.json.return_value = {"status": 409}
                        return r
                    seen_accts.add(acct)
                return await super().request(method, url, **kwargs)

        with patch("src.application.agents.qa_engineer.httpx.AsyncClient", VendorHTTPClient):
            s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
            final = await _approve_to_completion(service, session, project.id, s0, max_steps=12)

        assert final["is_completed"] is True
        assert final["current_phase"] == "COMPLETED"
        assert final["qa_status"] == "PASSED"
        assert final["security_status"] == "PASSED"
        assert len(gateway.played_calls) >= 10

        ws = Path(str(final["workspace_path"]))
        assert (ws / "docs" / "VENDOR_OPENAPI.json").exists()
        mock_repo = Path(
            git_service.get_repository_path(project.id, RepositoryType.MOCK_VENDOR_API)
        )
        assert (mock_repo / "Controllers" / "MockVendorController.cs").exists()

        manifest = session.query(GitReleaseManifestORM).filter_by(project_id=project.id).first()
        assert manifest is not None
        assert len(manifest.channel_commit_hash) == 40
        assert manifest.mock_commit_hash is not None and len(manifest.mock_commit_hash) == 40
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_sample03_brownfield_surgical_patch_pipeline(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_03, strict_order=True
    )
    try:
        project = _create_project(session, "Sample 03 Cassette Brownfield", enable_mock=False)
        baseline_src = SAMPLES_ROOT / "01-simple-crud-api" / "generated" / "channel-app"
        channel_repo = Path(git_service.init_repository(project.id, RepositoryType.CHANNEL_APP))
        export_clean_tree(baseline_src, channel_repo, clean_dst=False)
        base_commit = git_service.commit_changes(
            project.id, RepositoryType.CHANNEL_APP, "feat: seed Sample 01 baseline"
        )

        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[
                (False, "CS1501 overload mismatch on attempt 1"),
                (True, "Build succeeded. 0 Warning(s), 0 Error(s)."),
            ],
        )
        brd = (SAMPLES_ROOT / "03-brownfield-patch" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )

        with patch("src.application.agents.qa_engineer.httpx.AsyncClient", _ReplayHTTPClient):
            s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
            final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        assert final["current_phase"] == "COMPLETED"
        assert final["channel_commit_hash"] != base_commit
        assert len(gateway.played_calls) == 7

        controller = (channel_repo / "Controllers" / "StudentsController.cs").read_text(
            encoding="utf-8"
        )
        assert "search" in controller.lower()
        assert "count" in controller.lower()
        assert (channel_repo / "Models" / "Student.cs").exists()
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_build_self_healing_recovery_replays_attempt1_fail_to_attempt2_pass(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False
    )
    try:
        project = _create_project(
            session,
            "Self-Healing Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=False,
        )
        counters = _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[
                (False, "error CS0103: The name 'MissingSymbol' does not exist"),
                (True, "Build succeeded. 0 Error(s)."),
            ],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )
        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        assert final["build_success"] is True
        assert counters["channel_builds"] == 2
        agent3_calls = [c for c in gateway.played_calls if c["agent_key"] == "AGENT_3"]
        assert len(agent3_calls) == 2
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_qa_defect_detection_triggers_agent3_remediation_and_repass(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False, repeat_last_on_exhaust=True
    )
    try:
        project = _create_project(session, "QA Remediation Cassette", enable_mock=False)
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )

        qa_exec_count = {"runs": 0}
        seen_post_run2: set[str] = set()

        from src.application.agents.qa_engineer import QAEngineerAgent

        orig_qa_exec = QAEngineerAgent.execute

        async def counted_qa_exec(self: Any, ctx: Any, text: str) -> Any:
            qa_exec_count["runs"] += 1
            return await orig_qa_exec(self, ctx, text)

        monkeypatch.setattr(QAEngineerAgent, "execute", counted_qa_exec)

        class TwoRunClient(_ReplayHTTPClient):
            async def request(self, method: str, url: str, **kwargs: Any) -> MagicMock:
                is_student_post = method == "POST" and "/students" in url.lower()
                if qa_exec_count["runs"] == 1 and is_student_post:
                    r = MagicMock(status_code=500, text='{"status":500,"detail":"Simulated bug"}')
                    r.json.return_value = {"status": 500}
                    return r
                body = kwargs.get("json")
                if is_student_post and isinstance(body, dict):
                    email = str(body.get("email") or "")
                    if email and "@" in email and email in seen_post_run2:
                        r = MagicMock(status_code=409, text='{"status":409}')
                        r.json.return_value = {"status": 409}
                        return r
                    if email and "@" in email and len(str(body.get("fullName", ""))) >= 2:
                        seen_post_run2.add(email)
                return await super().request(method, url, **kwargs)

        with patch("src.application.agents.qa_engineer.httpx.AsyncClient", TwoRunClient):
            s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
            final = await _approve_to_completion(service, session, project.id, s0, max_steps=12)

        assert qa_exec_count["runs"] >= 2
        assert final["is_completed"] is True
        assert final["qa_status"] == "PASSED"
        assert len([c for c in gateway.played_calls if c["agent_key"] == "AGENT_3"]) >= 2
        runs = session.query(TestRunORM).filter_by(project_id=project.id).all()
        assert len(runs) >= 2
        assert runs[0].status == "FAILED"
        assert runs[-1].status == "PASSED"
        resolved_defects = (
            session.query(DefectORM).filter_by(project_id=project.id, status="RESOLVED").all()
        )
        assert len(resolved_defects) >= 1
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_human_spec_revision_loops_back_to_agent1_then_completes(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False, repeat_last_on_exhaust=True
    )
    try:
        project = _create_project(
            session,
            "Spec Revision Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=False,
        )
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )

        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        assert s0["spec_approved"] is False
        spec_calls_before = len([c for c in gateway.played_calls if c["agent_key"] == "AGENT_1"])

        # Reject SPEC gate and request specification revision
        pending = session.query(HumanApprovalORM).filter_by(status="PENDING").first()
        assert pending is not None
        service.approval_engine.resolve_approval(
            pending.id, approved=False, reviewer_comments="Add audit timestamp details."
        )
        session.commit()

        s_rev = await service.start_workflow(
            project_id=project.id,
            user_requirement="Please revise SPECIFICATION: clarify audit timestamp constraints.",
        )
        assert s_rev["spec_approved"] is False
        spec_calls_after = len([c for c in gateway.played_calls if c["agent_key"] == "AGENT_1"])
        assert spec_calls_after > spec_calls_before

        final = await _approve_to_completion(service, session, project.id, s_rev)
        assert final["is_completed"] is True
        assert final["current_phase"] == "COMPLETED"
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_optional_qa_disabled_records_skipped_never_passed(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False
    )
    try:
        project = _create_project(
            session,
            "QA Disabled Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=True,
        )
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )
        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        assert "SKIPPED" in str(final["qa_status"]).upper()
        assert final["qa_status"] != "PASSED"
        assert not any(c["agent_key"] == "AGENT_4" for c in gateway.played_calls)
        manifest = session.query(GitReleaseManifestORM).filter_by(project_id=project.id).first()
        assert manifest is not None
        assert "SKIPPED" in manifest.qa_status.upper()
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_optional_security_disabled_records_not_scanned_and_completes(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False
    )
    try:
        project = _create_project(
            session,
            "Security Disabled Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=False,
        )
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )
        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        assert final["security_status"] != "PASSED"
        assert not any(c["agent_key"] == "AGENT_5" for c in gateway.played_calls)
        manifest = session.query(GitReleaseManifestORM).filter_by(project_id=project.id).first()
        assert manifest is not None
        assert manifest.security_status != "PASSED"
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_critical_security_finding_blocks_release_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
):
    critical_payload = json.dumps({
        "findings": [
            {
                "severity": "CRITICAL",
                "vulnerability_type": "SQL_INJECTION",
                "target_repo": "channel-app",
                "file_path": "Repositories/StudentRepository.cs",
                "line_number": 10,
                "description": "Unsanitized SQL query execution detected.",
                "remediation_advice": "Use parameterized EF Core LINQ queries.",
            }
        ],
        "overall_summary": "Critical SQL injection finding blocks release.",
    })
    session, engine, git_service, resolver, tracker, _gateway, tmp = _make_isolated_env(
        CASSETTE_01,
        strict_order=False,
        response_overrides={"AGENT_5": [critical_payload]},
    )
    try:
        project = _create_project(
            session,
            "Critical Sec Block Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=True,
        )
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )
        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is False
        assert final["current_phase"] == "RELEASE_BLOCKED"
        scan = session.query(SecurityScanORM).filter_by(project_id=project.id).first()
        assert scan is not None
        assert scan.status == "FAILED"
        manifest = session.query(GitReleaseManifestORM).filter_by(project_id=project.id).first()
        assert manifest is None
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_cassette_checkpoint_persistence_and_resumption_across_all_gates(
    monkeypatch: pytest.MonkeyPatch,
):
    session, engine, git_service, resolver, tracker, _gateway, tmp = _make_isolated_env(
        CASSETTE_01, strict_order=False
    )
    try:
        project = _create_project(
            session,
            "Checkpoints Cassette",
            enable_mock=False,
            enable_qa=False,
            enable_security=True,
        )
        _patch_dotnet_runtime(
            monkeypatch,
            channel_build_results=[(True, "Build succeeded. 0 Error(s).")],
        )
        brd = (SAMPLES_ROOT / "01-simple-crud-api" / "BRD.md").read_text(encoding="utf-8")
        service = OrchestratorService(
            db=session, resolver=resolver, git_service=git_service, tracker=tracker
        )
        s0 = await service.start_workflow(project_id=project.id, user_requirement=brd)
        final = await _approve_to_completion(service, session, project.id, s0)

        assert final["is_completed"] is True
        phases = {
            cp.checkpoint_key
            for cp in session.query(WorkflowCheckpointORM).all()
        }
        assert {"SPECIFICATION", "DEVELOPMENT", "SECURITY_AUDIT", "RELEASE"}.issubset(phases)

        approvals = session.query(HumanApprovalORM).all()
        assert len(approvals) >= 3
        assert all(a.status == "APPROVED" for a in approvals)

        total_tokens = sum(u.total_tokens for u in session.query(TokenUsageORM).all())
        assert total_tokens > 0
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


def test_all_recorded_cassettes_integrity_schema_and_zero_secret_leaks():
    secret_patterns = (
        re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
        re.compile(r"bedrock-api-key-[A-Za-z0-9+/=_-]{16,}"),
        re.compile(r"gsk_[A-Za-z0-9]{20,}"),
        re.compile(r"sk-(?:proj-)?[A-Za-z0-9\-_]{20,}"),
    )
    for path in (CASSETTE_01, CASSETTE_02, CASSETTE_03):
        assert path.exists(), f"Missing recorded cassette: {path}"
        raw_text = path.read_text(encoding="utf-8")
        for rx in secret_patterns:
            assert rx.search(raw_text) is None, f"Secret pattern leaked in {path}"

        data = json.loads(raw_text)
        calls = data.get("calls", [])
        assert len(calls) >= 7
        assert [c["call_index"] for c in calls] == list(range(1, len(calls) + 1))
        for call in calls:
            assert call.get("agent_key") in {"AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4", "AGENT_5"}
            assert call["request"]["messages"]
            assert call["response"]["content"]
            assert call["response"]["usage"]["total_tokens"] > 0
