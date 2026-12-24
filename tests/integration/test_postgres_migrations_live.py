"""Live PostgreSQL 16 integration suite: Alembic migrations, full API/ORM query surface, and SQLite->Postgres migration."""

import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from scripts.migrate_sqlite_to_postgres import migrate_sqlite_to_postgres
from src.api.main import create_app
from src.application.guardrails.limits import ExecutionLimitsGuard
from src.domain.enums import ApprovalGateType, UserRole
from src.infrastructure.config import settings
from src.infrastructure.db.models import (
    Base,
    ProjectORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import get_db
from src.infrastructure.orchestration.approval_engine import ApprovalEngine


def _docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    res = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=10, check=False)
    return res.returncode == 0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_postgres_url() -> Iterator[str]:
    if not importlib.util.find_spec("psycopg"):
        pytest.skip("psycopg driver not installed in environment.")

    external_url = os.environ.get("AAISE_TEST_POSTGRES_URL", "").strip()
    if external_url:
        yield external_url
        return

    if not _docker_available():
        pytest.skip("Docker daemon not available for live PostgreSQL integration suite.")

    port = _free_port()
    cname = f"aaise-pg-test-{uuid.uuid4().hex[:10]}"
    pw = "aaise_pg_test_pw"
    db_name = "aaise_test"
    url = f"postgresql+psycopg://aaise:{pw}@127.0.0.1:{port}/{db_name}"

    start = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            cname,
            "-e",
            "POSTGRES_USER=aaise",
            "-e",
            f"POSTGRES_PASSWORD={pw}",
            "-e",
            f"POSTGRES_DB={db_name}",
            "-p",
            f"127.0.0.1:{port}:5432",
            "postgres:16-alpine",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if start.returncode != 0:
        pytest.skip(f"Could not start postgres:16-alpine container: {start.stderr}")

    try:
        ready = False
        for _ in range(45):
            chk = subprocess.run(
                ["docker", "exec", cname, "pg_isready", "-U", "aaise", "-d", db_name],
                capture_output=True,
                text=True,
                check=False,
            )
            if chk.returncode == 0:
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            pytest.fail("PostgreSQL container did not become ready in time.")
        # Brief pause for post-init restart inside postgres entrypoint
        time.sleep(1.0)
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True, text=True, check=False)


def test_postgres_alembic_roundtrip_full_api_queries_and_sqlite_migration(
    live_postgres_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    alembic_cmd = [sys.executable, "-m", "alembic"]
    pg_env = {**os.environ, "DATABASE_URL": live_postgres_url}

    # 1. Alembic upgrade head -> downgrade -1 -> upgrade head on live PostgreSQL 16
    up1 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=pg_env, capture_output=True, text=True, check=False)
    assert up1.returncode == 0, f"PG upgrade head failed:\n{up1.stdout}\n{up1.stderr}"

    down = subprocess.run([*alembic_cmd, "downgrade", "-1"], env=pg_env, capture_output=True, text=True, check=False)
    assert down.returncode == 0, f"PG downgrade -1 failed:\n{down.stdout}\n{down.stderr}"

    up2 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=pg_env, capture_output=True, text=True, check=False)
    assert up2.returncode == 0, f"PG re-upgrade head failed:\n{up2.stdout}\n{up2.stderr}"

    pg_engine = create_engine(live_postgres_url, pool_pre_ping=True)
    session_factory = sessionmaker(bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False)

    try:
        with pg_engine.connect() as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).fetchall()
            }
            assert "alembic_version" in tables
            assert len(tables - {"alembic_version"}) == 28
            head_rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert head_rev == "d0f6a8b2c453"

        # 2. Full API + ORM query suite against live PostgreSQL (Auth FOR UPDATE, Projects, Members,
        # Approvals + Sweep, Notifications, SSE Tickets, Analytics, Atomic Budget Ledger)
        monkeypatch.setattr(settings, "AAISE_AUTH_ENABLED", True)
        monkeypatch.setattr(
            settings,
            "AAISE_JWT_SECRET",
            SecretStr("aaise-postgres-live-jwt-secret-key-32-bytes-minimum!"),
        )
        monkeypatch.setattr(settings, "AAISE_ENV", "development")

        db = session_factory()
        app = create_app()
        app.dependency_overrides[get_db] = lambda: db

        try:
            with TestClient(app) as client:
                # Bootstrap via PostgreSQL SELECT ... FOR UPDATE
                boot = client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "pgadmin", "email": "pgadmin@example.com", "password": "AdminPassword123!"},
                )
                assert boot.status_code == 201, boot.text
                admin_hdr = {"Authorization": f"Bearer {boot.json()['access_token']}"}

                # Create DEVELOPER user + list users
                u_resp = client.post(
                    "/api/v1/auth/users",
                    headers=admin_hdr,
                    json={"username": "pgdev", "email": "pgdev@example.com", "password": "DevPassword123!", "role": "DEVELOPER"},
                )
                assert u_resp.status_code == 201
                dev_id = u_resp.json()["id"]
                assert len(client.get("/api/v1/auth/users", headers=admin_hdr).json()) == 2

                # Create project, assign/list/remove member, fetch agents
                p_resp = client.post(
                    "/api/v1/projects",
                    headers=admin_hdr,
                    json={"name": "PostgresProdApp", "target_framework": "python"},
                )
                assert p_resp.status_code == 201
                proj_id = uuid.UUID(p_resp.json()["id"])

                assert client.post(
                    f"/api/v1/projects/{proj_id}/members",
                    headers=admin_hdr,
                    json={"user_id": dev_id, "role": UserRole.DEVELOPER.value},
                ).status_code == 201
                assert len(client.get(f"/api/v1/projects/{proj_id}/members", headers=admin_hdr).json()) == 1
                assert client.get(f"/api/v1/projects/{proj_id}/agents", headers=admin_hdr).status_code == 200

                # Workflow run + approval + notifications + SSE ticket issue/consume
                run = WorkflowRunORM(project_id=proj_id, status="COMPLETED", current_phase="COMPLETED")
                db.add(run)
                db.commit()

                ae = ApprovalEngine(db)
                appr = ae.create_approval_request(run.id, ApprovalGateType.DEVELOPMENT, "Approve PG build")
                db.commit()
                ae.sweep_stale_approvals()

                notifs = client.get("/api/v1/workflow/notifications", headers=admin_hdr).json()["notifications"]
                assert len(notifs) >= 1
                assert client.post(
                    f"/api/v1/workflow/notifications/{notifs[0]['id']}/read",
                    headers=admin_hdr,
                ).status_code == 200

                ticket_resp = client.post(
                    "/api/v1/auth/sse-ticket",
                    headers=admin_hdr,
                    json={"workflow_run_id": str(run.id)},
                )
                assert ticket_resp.status_code == 200
                ticket = ticket_resp.json()["ticket"]
                with client.stream(
                    "GET", f"/api/v1/workflow/{run.id}/stream?ticket={ticket}&poll_interval=0.05&max_seconds=1"
                ) as s1:
                    assert s1.status_code == 200
                    _ = "".join(s1.iter_text())
                assert client.get(f"/api/v1/workflow/{run.id}/stream?ticket={ticket}").status_code == 401

                # Analytics queries across all 5 endpoints on PostgreSQL
                for ep in ("overview", "tokens", "qa-reports", "security", "approvals"):
                    r = client.get(f"/api/v1/analytics/{ep}?project_id={proj_id}", headers=admin_hdr)
                    assert r.status_code == 200, f"Analytics {ep} failed on PG: {r.text}"

                # Atomic TokenBudgetLedgerORM reserve/reconcile/top-up via PostgreSQL FOR UPDATE
                assert ExecutionLimitsGuard.reserve_token_budget(db, proj_id, 500, max_project_tokens=1000, max_global_tokens=5000) == 500
                ExecutionLimitsGuard.reconcile_token_reservation(db, proj_id, 500, 400, max_project_tokens=1000, max_global_tokens=5000)
                new_lim = ExecutionLimitsGuard.grant_budget_top_up(db, proj_id, scope="project", grant_tokens=2000, actor="pgadmin")
                assert new_lim >= 3000

                assert client.delete(
                    f"/api/v1/projects/{proj_id}/members/{dev_id}",
                    headers=admin_hdr,
                ).status_code == 200
                assert appr.id is not None
        finally:
            app.dependency_overrides.clear()
            db.close()

        # 3. SQLite -> PostgreSQL migration script (dry-run + live + idempotent re-run)
        sqlite_file = tmp_path / "source_poc.db"
        sqlite_url = f"sqlite:///{sqlite_file.as_posix()}"
        sq_engine = create_engine(sqlite_url)
        Base.metadata.create_all(bind=sq_engine)
        sq_session = sessionmaker(bind=sq_engine)()
        migrated_proj_id = uuid.uuid4()
        try:
            sq_session.add(ProjectORM(id=migrated_proj_id, name="MigratedFromSQLite", target_framework="python"))
            sq_session.commit()
        finally:
            sq_session.close()
            sq_engine.dispose()

        dry = migrate_sqlite_to_postgres(sqlite_url, live_postgres_url, dry_run=True)
        assert dry["projects"] == 1
        live = migrate_sqlite_to_postgres(sqlite_url, live_postgres_url, dry_run=False)
        assert live["projects"] == 1
        # Idempotent re-run must not crash on PK conflict
        migrate_sqlite_to_postgres(sqlite_url, live_postgres_url, dry_run=False)

        with pg_engine.connect() as conn:
            found_name = conn.execute(
                text("SELECT name FROM projects WHERE id = :pid"), {"pid": migrated_proj_id}
            ).scalar()
            assert found_name == "MigratedFromSQLite"
    finally:
        pg_engine.dispose()
