import os
import sqlite3
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api.main import create_app
from src.application.guardrails.limits import (
    GLOBAL_BUDGET_SCOPE_KEY,
    ExecutionLimitsGuard,
    TokenBudgetExceededError,
)
from src.application.orchestration.orchestrator_service import OrchestratorService
from src.domain.enums import ApprovalGateType, LLMProvider, UserRole
from src.domain.exceptions import LLMError, LLMRateLimitError, ValidationError
from src.infrastructure.auth import create_access_token
from src.infrastructure.config import settings
from src.infrastructure.db.models import (
    Base,
    HumanApprovalORM,
    NotificationORM,
    ProjectORM,
    TokenBudgetLedgerORM,
    UserORM,
    WorkflowCheckpointORM,
    WorkflowEventORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import get_db
from src.infrastructure.llm.provider_resolver import (
    LLMProviderResolver,
    ResolvedAgentExecutionConfig,
)
from src.infrastructure.llm.resilience import (
    CircuitState,
    ProviderCircuitBreaker,
    TokenBucketRateLimiter,
    is_retryable_provider_error,
)
from src.ports.llm_gateway import LLMMessage, LLMRequest, LLMResponse, TokenUsage


class _FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_response(provider: LLMProvider, model: str, tokens: int = 100) -> LLMResponse:
    return LLMResponse(
        content="ok",
        provider=provider,
        model=model,
        usage=TokenUsage(prompt_tokens=tokens // 2, completion_tokens=tokens - tokens // 2, total_tokens=tokens),
        latency_ms=10.0,
        finish_reason="stop",
    )


@pytest.mark.asyncio
async def test_token_bucket_rate_limiter_enforces_rpm_and_fails_over():
    clock = _FakeClock()
    limiter = TokenBucketRateLimiter(default_rpm=2, max_wait_seconds=0.0, clock=clock)
    cb = ProviderCircuitBreaker(failure_threshold=3, window_seconds=60.0, recovery_seconds=300.0, clock=clock)

    primary = MagicMock()
    primary.complete = AsyncMock(return_value=_make_response(LLMProvider.GEMINI, "gemini-2.5-flash"))
    fallback = MagicMock()
    fallback.complete = AsyncMock(return_value=_make_response(LLMProvider.GROQ, "openai/gpt-oss-120b"))

    resolver = LLMProviderResolver(rate_limiter=limiter, circuit_breaker=cb)
    resolved = ResolvedAgentExecutionConfig(
        project_id=None,
        agent_type="AGENT_1",
        provider=LLMProvider.GEMINI,
        model="gemini-2.5-flash",
        adapter=primary,
        fallback_provider=LLMProvider.GROQ,
        fallback_model="openai/gpt-oss-120b",
        fallback_adapter=fallback,
    )
    req = LLMRequest(
        provider=LLMProvider.GEMINI,
        model="gemini-2.5-flash",
        fallback_provider=LLMProvider.GROQ,
        fallback_model="openai/gpt-oss-120b",
        messages=[LLMMessage(role="user", content="hello")],
    )

    r1 = await resolver.execute_request(resolved, req, max_primary_retries=0)
    r2 = await resolver.execute_request(resolved, req, max_primary_retries=0)
    # 3rd immediate call exceeds 2 RPM -> bounded wait rejects -> automatic failover to GROQ
    r3 = await resolver.execute_request(resolved, req, max_primary_retries=0)
    assert r1.provider == LLMProvider.GEMINI
    assert r2.provider == LLMProvider.GEMINI
    assert r3.provider == LLMProvider.GROQ

    # After 30s, 1 token refills for GEMINI
    clock.advance(30.0)
    r4 = await resolver.execute_request(resolved, req, max_primary_retries=0)
    assert r4.provider == LLMProvider.GEMINI


@pytest.mark.asyncio
async def test_circuit_breaker_failure_classification_open_failover_and_single_half_open_probe():
    clock = _FakeClock()
    cb = ProviderCircuitBreaker(failure_threshold=3, window_seconds=60.0, recovery_seconds=300.0, clock=clock)
    limiter = TokenBucketRateLimiter(default_rpm=0, clock=clock)

    # Permanent errors MUST NOT trip circuit
    for perm in (
        LLMError("gemini", "m", "401 Unauthorized: invalid api key"),
        LLMError("gemini", "m", "400 Bad Request: malformed request"),
        ValidationError("model", "bad model"),
    ):
        assert is_retryable_provider_error(perm) is False
        assert cb.record_failure("gemini", perm) == CircuitState.CLOSED
    assert cb.get_state("gemini") == CircuitState.CLOSED

    # 3 retryable failures within 60s trip circuit OPEN
    primary = MagicMock()
    primary.complete = AsyncMock(side_effect=LLMRateLimitError("gemini", "gemini-2.5-flash", "429 Too Many Requests"))
    fallback = MagicMock()
    fallback.complete = AsyncMock(return_value=_make_response(LLMProvider.GROQ, "openai/gpt-oss-120b"))

    resolver = LLMProviderResolver(rate_limiter=limiter, circuit_breaker=cb)
    resolved = ResolvedAgentExecutionConfig(
        project_id=None,
        agent_type="AGENT_1",
        provider=LLMProvider.GEMINI,
        model="gemini-2.5-flash",
        adapter=primary,
        fallback_provider=LLMProvider.GROQ,
        fallback_model="openai/gpt-oss-120b",
        fallback_adapter=fallback,
    )
    req = LLMRequest(
        provider=LLMProvider.GEMINI,
        model="gemini-2.5-flash",
        fallback_provider=LLMProvider.GROQ,
        fallback_model="openai/gpt-oss-120b",
        messages=[LLMMessage(role="user", content="hi")],
    )

    for _ in range(3):
        resp = await resolver.execute_request(resolved, req, max_primary_retries=0)
        assert resp.provider == LLMProvider.GROQ
    assert cb.get_state("gemini") == CircuitState.OPEN
    assert primary.complete.call_count == 3

    # 4th call while OPEN must skip primary completely (0 primary invocations) and immediately failover
    resp4 = await resolver.execute_request(resolved, req, max_primary_retries=0)
    assert resp4.provider == LLMProvider.GROQ
    assert primary.complete.call_count == 3

    # Advance 300s -> HALF_OPEN allows strictly ONE probe; concurrent second request is blocked
    clock.advance(300.0)
    assert cb.get_state("gemini") == CircuitState.HALF_OPEN
    assert cb.allow_request("gemini") is True
    assert cb.allow_request("gemini") is False  # stampede prevented

    # Failed probe re-opens circuit
    cb.record_failure("gemini", LLMError("gemini", "m", "503 Service Unavailable"))
    assert cb.get_state("gemini") == CircuitState.OPEN

    # Advance another 300s -> successful probe recovers to CLOSED
    clock.advance(300.0)
    assert cb.allow_request("gemini") is True
    cb.record_success("gemini")
    assert cb.get_state("gemini") == CircuitState.CLOSED


def test_atomic_budget_ledger_concurrency_actual_over_estimated_and_zero_unlimited():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine)

    proj_a = uuid.uuid4()
    proj_b = uuid.uuid4()

    # Concurrent reservations competing for global cap of 1,000 tokens (5 threads x 300 = 1,500)
    # Strictly at most 3 can succeed (3 * 300 = 900 <= 1,000); 2 must raise TokenBudgetExceededError(scope="global")
    successes: list[int] = []
    failures: list[str] = []
    lock = threading.Lock()

    def _worker(pid: uuid.UUID) -> None:
        s = session_factory()
        try:
            res = ExecutionLimitsGuard.reserve_token_budget(
                s, pid, 300, max_project_tokens=10_000, max_global_tokens=1000
            )
            with lock:
                successes.append(res)
        except TokenBudgetExceededError as exc:
            with lock:
                failures.append(exc.scope)
        finally:
            s.close()

    threads = [threading.Thread(target=_worker, args=(proj_a if i % 2 == 0 else proj_b,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(successes) == 3
    assert failures == ["global", "global"]

    # Release one failed call (actual=0) -> reserved drops by 300
    db = session_factory()
    try:
        ExecutionLimitsGuard.reconcile_token_reservation(
            db, proj_a, 300, 0, max_project_tokens=10_000, max_global_tokens=1000
        )
        g_row = db.query(TokenBudgetLedgerORM).filter_by(scope_key=GLOBAL_BUDGET_SCOPE_KEY).first()
        assert g_row is not None
        assert g_row.reserved_tokens == 600
        assert g_row.used_tokens == 0

        # Actual > estimated crossing cap MUST commit truthful usage AND raise TokenBudgetExceededError
        with pytest.raises(TokenBudgetExceededError) as exc_info:
            ExecutionLimitsGuard.reconcile_token_reservation(
                db, proj_a, 300, 800, max_project_tokens=10_000, max_global_tokens=1000
            )
        assert exc_info.value.scope == "global"
        db.refresh(g_row)
        assert g_row.used_tokens == 800
        assert g_row.reserved_tokens == 300

        # 0 = unlimited test on fresh project (with global limit set to 0)
        g_row.limit_tokens = 0
        db.commit()
        proj_c = uuid.uuid4()
        assert ExecutionLimitsGuard.reserve_token_budget(
            db, proj_c, 500_000, max_project_tokens=0, max_global_tokens=0
        ) == 500_000
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.mark.asyncio
async def test_budget_pause_idempotent_rbac_top_up_resume_and_docker_cleanup_skip(monkeypatch, tmp_path: Path):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    monkeypatch.setattr(settings, "AAISE_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "AAISE_JWT_SECRET", SecretStr("aaise-test-jwt-secret-key-at-least-32-chars-long!"))
    monkeypatch.setattr(settings, "AAISE_BUDGET_APPROVAL_GRANT_TOKENS", 5000)

    try:
        admin = UserORM(username="admin1", email="a@ex.com", password_hash="x", role=UserRole.ADMIN.value, is_active=True)
        dev = UserORM(username="dev1", email="d@ex.com", password_hash="x", role=UserRole.DEVELOPER.value, is_active=True)
        db.add_all([admin, dev])
        db.flush()

        project = ProjectORM(name="BudgetProj", target_framework="python", owner_id=admin.id)
        db.add(project)
        db.flush()

        run = WorkflowRunORM(project_id=project.id, status="RUNNING", current_phase="DEVELOPMENT")
        db.add(run)
        db.commit()

        # Simulate orchestrator catching TokenBudgetExceededError twice (idempotency check)
        cleanup_calls: list[str] = []
        monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")
        from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner

        monkeypatch.setattr(
            DockerSandboxRunner,
            "cleanup_workflow_resources",
            lambda self, rid: cleanup_calls.append(rid),
        )

        class _BoomGraph:
            async def ainvoke(self, *_args, **_kwargs):
                raise TokenBudgetExceededError("cap hit", used_tokens=1000, max_tokens=1000, scope="project")

        from src.application.orchestration import orchestrator_service as orch_mod

        mock_git = MagicMock()
        mock_git.base_workspace_dir = tmp_path
        svc = OrchestratorService(db=db, resolver=MagicMock(), git_service=mock_git)
        monkeypatch.setattr(orch_mod.WorkflowGraphBuilder, "build_graph", lambda self: _BoomGraph())

        await svc.start_workflow(project_id=project.id, user_requirement="build app", workflow_run_id=run.id)
        # Second invocation on same run must reuse existing pending BUDGET_PAUSED gate (idempotent)
        await svc.start_workflow(project_id=project.id, user_requirement="build app", workflow_run_id=run.id)

        db.refresh(run)
        assert run.status == "AWAITING_APPROVAL"
        assert run.current_phase == "BUDGET_PAUSED"
        assert cleanup_calls == [], "Docker cleanup MUST be skipped while AWAITING_APPROVAL"

        gates = db.query(HumanApprovalORM).filter_by(workflow_run_id=run.id, gate_type=ApprovalGateType.BUDGET_PAUSED.value).all()
        assert len(gates) == 1
        gate = gates[0]
        assert db.query(NotificationORM).filter_by(approval_id=gate.id).count() == 1
        cp = db.query(WorkflowCheckpointORM).filter_by(workflow_run_id=run.id, checkpoint_key="budget_paused").first()
        assert cp is not None

        # Pre-seed project ledger at cap=1000, used=1000
        db.add(TokenBudgetLedgerORM(scope_key=f"project:{project.id}", limit_tokens=1000, used_tokens=1000, reserved_tokens=0, approved_bonus_tokens=0))
        db.commit()

        # Assign dev to project and verify DEVELOPER gets 403 on BUDGET_PAUSED approval
        from src.infrastructure.db.models import ProjectMemberORM

        db.add(ProjectMemberORM(project_id=project.id, user_id=dev.id, role=UserRole.DEVELOPER.value))
        db.commit()

        app = create_app()
        app.dependency_overrides[get_db] = lambda: db
        monkeypatch.setattr("src.api.routes.workflow._run_orchestrator_job", MagicMock())
        dev_tok = create_access_token(user_id=dev.id, username="dev1", role=UserRole.DEVELOPER)
        admin_tok = create_access_token(user_id=admin.id, username="admin1", role=UserRole.ADMIN)

        with TestClient(app) as client:
            r_dev = client.post(
                "/api/v1/workflow/approval/resolve",
                headers={"Authorization": f"Bearer {dev_tok}"},
                json={"approval_id": str(gate.id), "approved": True},
            )
            assert r_dev.status_code == 403

            # ADMIN approves -> grants top-up (+5000), restores phase, logs WORKFLOW_BUDGET_GRANTED
            r_adm = client.post(
                "/api/v1/workflow/approval/resolve",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"approval_id": str(gate.id), "approved": True},
            )
            assert r_adm.status_code == 200

        db.refresh(run)
        assert run.status == "RUNNING"
        assert run.current_phase == "SPECIFICATION"
        grant_ev = db.query(WorkflowEventORM).filter_by(workflow_run_id=run.id, event_type="WORKFLOW_BUDGET_GRANTED").first()
        assert grant_ev is not None
        assert "admin1" in grant_ev.event_payload

        # Resumed workflow can now reserve 1000 more tokens without immediately re-failing!
        assert ExecutionLimitsGuard.reserve_token_budget(db, project.id, 1000, max_project_tokens=1000, max_global_tokens=0) == 1000
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_alembic_migration_roundtrip_for_token_budget_ledger(tmp_path: Path):
    db_file = tmp_path / "alembic_step224.db"
    alembic_cmd = [sys.executable, "-m", "alembic"]
    full_env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}

    up1 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up1.returncode == 0, f"upgrade head failed: {up1.stdout}\n{up1.stderr}"

    conn = sqlite3.connect(db_file)
    try:
        row = conn.execute(
            "SELECT scope_key, limit_tokens, used_tokens, reserved_tokens, approved_bonus_tokens "
            "FROM token_budget_ledger WHERE scope_key = 'global'"
        ).fetchone()
        assert row == ("global", 0, 0, 0, 0)
    finally:
        conn.close()

    down = subprocess.run([*alembic_cmd, "downgrade", "-1"], env=full_env, capture_output=True, text=True, check=False)
    assert down.returncode == 0, f"downgrade -1 failed: {down.stdout}\n{down.stderr}"

    up2 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up2.returncode == 0, f"re-upgrade head failed: {up2.stdout}\n{up2.stderr}"
