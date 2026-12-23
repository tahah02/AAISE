import base64
import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api.main import create_app
from src.domain.enums import ApprovalGateType, UserRole
from src.infrastructure.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    validate_auth_startup_config,
    verify_password,
)
from src.infrastructure.config import settings
from src.infrastructure.db.models import (
    Base,
    NotificationORM,
    ProjectORM,
    SSETicketORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import get_db
from src.infrastructure.orchestration.approval_engine import ApprovalEngine

_TEST_JWT_SECRET = "aaise-test-jwt-secret-key-at-least-32-chars-long!"


@pytest.fixture
def auth_env(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    monkeypatch.setattr(settings, "AAISE_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "AAISE_JWT_SECRET", SecretStr(_TEST_JWT_SECRET))

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    try:
        yield client, db
    finally:
        app.dependency_overrides.clear()
        db.close()
        Base.metadata.drop_all(bind=engine)


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_password_hashing_and_jwt_rejects_alg_none_and_tampered_tokens(monkeypatch):
    monkeypatch.setattr(settings, "AAISE_JWT_SECRET", SecretStr(_TEST_JWT_SECRET))
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("pbkdf2_sha256$600000$")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass123!", hashed) is False

    uid = uuid.uuid4()
    tok = create_access_token(user_id=uid, username="alice", role=UserRole.ARCHITECT)
    claims = decode_access_token(tok)
    assert claims["sub"] == str(uid)
    assert claims["role"] == "ARCHITECT"
    assert claims["iss"] == settings.AAISE_JWT_ISSUER
    assert claims["aud"] == settings.AAISE_JWT_AUDIENCE
    assert claims["jti"]

    def _sign_raw(payload_dict: dict[str, object]) -> str:
        h = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode()).rstrip(b"=").decode()
        p = base64.urlsafe_b64encode(json.dumps(payload_dict, separators=(",", ":")).encode()).rstrip(b"=").decode()
        sig = hmac.new(_TEST_JWT_SECRET.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
        s = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
        return f"{h}.{p}.{s}"

    now = int(time.time())
    # Future iat (> 60s clock skew) rejected
    future_iat_tok = _sign_raw({
        "iss": settings.AAISE_JWT_ISSUER,
        "aud": settings.AAISE_JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "sub": str(uid),
        "iat": now + 600,
        "exp": now + 3600,
    })
    with pytest.raises(Exception) as exc_iat:
        decode_access_token(future_iat_tok)
    assert getattr(exc_iat.value, "status_code", None) == 401

    # Excessive expiry (> max TTL) rejected
    excessive_exp_tok = _sign_raw({
        "iss": settings.AAISE_JWT_ISSUER,
        "aud": settings.AAISE_JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "sub": str(uid),
        "iat": now,
        "exp": now + settings.AAISE_JWT_MAX_TTL_SECONDS + 3600,
    })
    with pytest.raises(Exception) as exc_exp:
        decode_access_token(excessive_exp_tok)
    assert getattr(exc_exp.value, "status_code", None) == 401

    # Wrong issuer rejected
    bad_iss_tok = _sign_raw({
        "iss": "other-issuer",
        "aud": settings.AAISE_JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "sub": str(uid),
        "iat": now,
        "exp": now + 600,
    })
    with pytest.raises(Exception) as exc_iss:
        decode_access_token(bad_iss_tok)
    assert getattr(exc_iss.value, "status_code", None) == 401

    # Non-UUID jti rejected (401)
    bad_jti_tok = _sign_raw({
        "iss": settings.AAISE_JWT_ISSUER,
        "aud": settings.AAISE_JWT_AUDIENCE,
        "jti": "not-a-valid-uuid",
        "sub": str(uid),
        "iat": now,
        "exp": now + 600,
    })
    with pytest.raises(Exception) as exc_jti:
        decode_access_token(bad_jti_tok)
    assert getattr(exc_jti.value, "status_code", None) == 401

    # Short JWT secret (< 32 bytes) and degenerate repeated-char secret ("a" * 32) rejected fail-closed
    for weak_secret in ("too-short-secret", "a" * 32):
        monkeypatch.setattr(settings, "AAISE_JWT_SECRET", SecretStr(weak_secret))
        with pytest.raises(Exception) as exc_short:
            create_access_token(user_id=uid, username="alice", role=UserRole.ARCHITECT)
        assert getattr(exc_short.value, "status_code", None) == 500
    monkeypatch.setattr(settings, "AAISE_JWT_SECRET", SecretStr(_TEST_JWT_SECRET))

    # alg: none attack rejected
    h_none = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    p_fake = base64.urlsafe_b64encode(json.dumps({"sub": str(uid), "exp": 9999999999}).encode()).rstrip(b"=").decode()
    with pytest.raises(Exception) as exc_info:
        decode_access_token(f"{h_none}.{p_fake}.")
    assert getattr(exc_info.value, "status_code", None) == 401

    # Tampered signature rejected
    parts = tok.split(".")
    with pytest.raises(Exception) as exc_sig:
        decode_access_token(f"{parts[0]}.{parts[1]}.tampered_sig")
    assert getattr(exc_sig.value, "status_code", None) == 401


def test_unauthenticated_requests_return_401(auth_env):
    client, _db = auth_env
    for method, path in (
        ("GET", "/api/v1/projects"),
        ("POST", "/api/v1/projects"),
        ("GET", "/api/v1/workflow/notifications"),
        ("GET", "/api/v1/analytics/overview"),
        ("GET", "/api/v1/auth/me"),
    ):
        resp = client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"


def test_bootstrap_rbac_project_isolation_scoped_notifications_and_sse_ticket(auth_env):
    client, db = auth_env

    # 1. Bootstrap first ADMIN; second bootstrap returns 403
    boot = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "rootadmin", "email": "admin@example.com", "password": "AdminPassword123!"},
    )
    assert boot.status_code == 201
    admin_token = boot.json()["access_token"]

    boot2 = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "second", "email": "second@example.com", "password": "AdminPassword123!"},
    )
    assert boot2.status_code == 403

    # 2. Admin creates ARCHITECT, DEVELOPER, VIEWER
    users: dict[str, dict[str, str]] = {}
    for uname, role in (("arch1", "ARCHITECT"), ("dev1", "DEVELOPER"), ("view1", "VIEWER")):
        cr = client.post(
            "/api/v1/auth/users",
            headers=_auth_hdr(admin_token),
            json={"username": uname, "email": f"{uname}@example.com", "password": "UserPass123!", "role": role},
        )
        assert cr.status_code == 201
        lg = client.post("/api/v1/auth/login", json={"username": uname, "password": "UserPass123!"})
        assert lg.status_code == 200
        users[uname] = {"id": cr.json()["id"], "token": lg.json()["access_token"]}

    # Non-admin cannot create users
    assert (
        client.post(
            "/api/v1/auth/users",
            headers=_auth_hdr(users["arch1"]["token"]),
            json={"username": "x", "email": "x@example.com", "password": "UserPass123!", "role": "VIEWER"},
        ).status_code
        == 403
    )

    # 3. ARCHITECT creates project -> created_by matches authenticated identity; DEVELOPER/VIEWER cannot create
    assert (
        client.post(
            "/api/v1/projects",
            headers=_auth_hdr(users["dev1"]["token"]),
            json={"name": "DevProj", "target_framework": "python"},
        ).status_code
        == 403
    )

    p_resp = client.post(
        "/api/v1/projects",
        headers=_auth_hdr(users["arch1"]["token"]),
        json={"name": "ArchProj", "target_framework": "python"},
    )
    assert p_resp.status_code == 201
    proj_id = uuid.UUID(p_resp.json()["id"])
    proj_row = db.query(ProjectORM).filter_by(id=proj_id).first()
    assert proj_row is not None
    assert proj_row.created_by == "arch1"
    assert str(proj_row.owner_id) == users["arch1"]["id"]

    # 4. Project isolation: dev1 & view1 cannot see or access ArchProj before assignment
    assert client.get("/api/v1/projects", headers=_auth_hdr(users["dev1"]["token"])).json() == []
    assert client.get(f"/api/v1/projects/{proj_id}/agents", headers=_auth_hdr(users["dev1"]["token"])).status_code == 403

    # Assign dev1 and view1 to ArchProj
    for uname, role in (("dev1", "DEVELOPER"), ("view1", "VIEWER")):
        m_resp = client.post(
            f"/api/v1/projects/{proj_id}/members",
            headers=_auth_hdr(users["arch1"]["token"]),
            json={"user_id": users[uname]["id"], "role": role},
        )
        assert m_resp.status_code == 201

    assert len(client.get("/api/v1/projects", headers=_auth_hdr(users["dev1"]["token"])).json()) == 1
    assert client.get(f"/api/v1/projects/{proj_id}/agents", headers=_auth_hdr(users["view1"]["token"])).status_code == 200

    # User list & project member list/remove RBAC checks
    assert client.get("/api/v1/auth/users", headers=_auth_hdr(users["arch1"]["token"])).status_code == 200
    assert client.get("/api/v1/auth/users", headers=_auth_hdr(users["dev1"]["token"])).status_code == 403
    members_resp = client.get(f"/api/v1/projects/{proj_id}/members", headers=_auth_hdr(users["arch1"]["token"]))
    assert members_resp.status_code == 200
    assert {m["username"] for m in members_resp.json()} == {"dev1", "view1"}
    assert (
        client.delete(
            f"/api/v1/projects/{proj_id}/members/{users['view1']['id']}",
            headers=_auth_hdr(users["dev1"]["token"]),
        ).status_code
        == 403
    )

    # DEVELOPER cannot reconfigure agents (403); VIEWER cannot approve (403)
    assert (
        client.put(
            f"/api/v1/projects/{proj_id}/agents",
            headers=_auth_hdr(users["dev1"]["token"]),
            json={"agent2_enabled": False},
        ).status_code
        == 403
    )

    # 5. Approval & scoped notifications
    run = WorkflowRunORM(project_id=proj_id, status="COMPLETED", current_phase="COMPLETED")
    db.add(run)
    db.commit()
    ae = ApprovalEngine(db)
    approval = ae.create_approval_request(run.id, ApprovalGateType.DEVELOPMENT, "Approve code")
    db.commit()

    # Recipient-targeted notification isolation: target arch1 only -> dev1 cannot read or mark read
    notif = db.query(NotificationORM).filter_by(approval_id=approval.id).first()
    assert notif is not None
    notif.recipient_user_id = uuid.UUID(users["arch1"]["id"])
    db.commit()

    assert client.get("/api/v1/workflow/notifications", headers=_auth_hdr(users["dev1"]["token"])).json()["notifications"] == []
    assert (
        client.post(
            f"/api/v1/workflow/notifications/{notif.id}/read",
            headers=_auth_hdr(users["dev1"]["token"]),
        ).status_code
        == 403
    )
    assert (
        len(client.get("/api/v1/workflow/notifications", headers=_auth_hdr(users["arch1"]["token"])).json()["notifications"])
        == 1
    )

    # VIEWER cannot resolve approval (403); DEVELOPER can resolve -> updated_by == "dev1"
    assert (
        client.post(
            "/api/v1/workflow/approval/resolve",
            headers=_auth_hdr(users["view1"]["token"]),
            json={"approval_id": str(approval.id), "approved": True},
        ).status_code
        == 403
    )
    res_ok = client.post(
        "/api/v1/workflow/approval/resolve",
        headers=_auth_hdr(users["dev1"]["token"]),
        json={"approval_id": str(approval.id), "approved": True},
    )
    assert res_ok.status_code == 200
    db.refresh(approval)
    assert approval.updated_by == "dev1"

    # 6. DB-backed, workflow-bound, single-use SSE ticket (raw ticket never in DB/logs; cross-run & replay blocked)
    run2 = WorkflowRunORM(project_id=proj_id, status="COMPLETED", current_phase="COMPLETED")
    db.add(run2)
    db.commit()

    t_resp = client.post(
        "/api/v1/auth/sse-ticket",
        headers=_auth_hdr(users["dev1"]["token"]),
        json={"workflow_run_id": str(run.id)},
    )
    assert t_resp.status_code == 200
    ticket = t_resp.json()["ticket"]

    # Raw ticket MUST NEVER appear in sse_tickets DB table (only SHA-256 hash stored)
    ticket_rows = db.query(SSETicketORM).all()
    assert len(ticket_rows) == 1
    assert ticket_rows[0].token_hash != ticket
    assert ticket_rows[0].token_hash == hashlib.sha256(ticket.encode("utf-8")).hexdigest()
    assert ticket not in repr(ticket_rows[0].__dict__)

    # Cross-run reuse on run2 rejected (401) without consuming run1's ticket
    s_wrong_run = client.get(f"/api/v1/workflow/{run2.id}/stream?ticket={ticket}")
    assert s_wrong_run.status_code == 401

    # Valid run1 stream succeeds once
    with client.stream("GET", f"/api/v1/workflow/{run.id}/stream?ticket={ticket}&poll_interval=0.05&max_seconds=1") as s1:
        assert s1.status_code == 200
        _ = "".join(s1.iter_text())

    # Replay on run1 rejected (401)
    s2 = client.get(f"/api/v1/workflow/{run.id}/stream?ticket={ticket}")
    assert s2.status_code == 401


def test_bootstrap_secret_owner_backfill_and_prod_startup_fail_closed(auth_env, monkeypatch):
    client, db = auth_env

    # Create a pre-existing ownerless project before bootstrap
    legacy_proj = ProjectORM(name="LegacyOwnerless", target_framework="python", owner_id=None)
    db.add(legacy_proj)
    db.commit()

    # Local without bootstrap secret -> requires_bootstrap_secret is False
    st_local = client.get("/api/v1/auth/status").json()
    assert st_local["requires_bootstrap_secret"] is False

    monkeypatch.setattr(settings, "AAISE_BOOTSTRAP_SECRET", SecretStr("top-secret-bootstrap-token"))
    st_with_secret = client.get("/api/v1/auth/status").json()
    assert st_with_secret["requires_bootstrap_secret"] is True

    # Missing or wrong X-Bootstrap-Secret rejected with 403
    bad_boot = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "admin1", "email": "admin1@example.com", "password": "AdminPassword123!"},
    )
    assert bad_boot.status_code == 403

    # Correct secret succeeds and deterministically backfills owner_id on legacy project
    ok_boot = client.post(
        "/api/v1/auth/bootstrap",
        headers={"X-Bootstrap-Secret": "top-secret-bootstrap-token"},
        json={"username": "admin1", "email": "admin1@example.com", "password": "AdminPassword123!"},
    )
    assert ok_boot.status_code == 201
    admin_id = ok_boot.json()["user"]["id"]
    db.refresh(legacy_proj)
    assert str(legacy_proj.owner_id) == admin_id

    # Staging/production startup fail-closed when auth disabled OR bootstrap secret missing
    monkeypatch.setattr(settings, "AAISE_ENV", "production")
    monkeypatch.setattr(settings, "AAISE_AUTH_ENABLED", False)
    with pytest.raises(RuntimeError, match="AAISE_AUTH_ENABLED=false is forbidden"):
        validate_auth_startup_config()

    monkeypatch.setattr(settings, "AAISE_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "AAISE_BOOTSTRAP_SECRET", None)
    with pytest.raises(RuntimeError, match="AAISE_BOOTSTRAP_SECRET is required"):
        validate_auth_startup_config()

    monkeypatch.setattr(settings, "AAISE_BOOTSTRAP_SECRET", SecretStr("prod-bootstrap-secret"))
    validate_auth_startup_config()


def test_bootstrap_unexpected_integrity_error_returns_500_not_403(auth_env, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    client, db = auth_env
    original_flush = db.flush

    def _boom_flush(*args, **kwargs):
        raise IntegrityError("INSERT INTO users ...", {}, Exception("simulated NOT NULL constraint"))

    monkeypatch.setattr(db, "flush", _boom_flush)
    try:
        with TestClient(client.app, raise_server_exceptions=False) as raw_client:
            resp = raw_client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "admin1", "email": "admin1@example.com", "password": "AdminPassword123!"},
            )
            assert resp.status_code == 500
    finally:
        monkeypatch.setattr(db, "flush", original_flush)


def test_uvicorn_access_and_error_loggers_redact_sse_ticket_and_security_headers(auth_env):
    import io
    import logging

    from src.infrastructure.logging_sanitizer import install_global_log_sanitizer

    client, _ = auth_env
    resp = client.get("/api/v1/auth/status")
    assert resp.status_code == 200
    assert resp.headers.get("referrer-policy") == "no-referrer"
    assert resp.headers.get("x-content-type-options") == "nosniff"

    raw_ticket = "raw-one-time-sse-ticket-secret-99999"
    for logger_name in ("uvicorn.access", "uvicorn.error"):
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        target_logger = logging.getLogger(logger_name)
        prev_level = target_logger.level
        prev_disabled = target_logger.disabled
        target_logger.setLevel(logging.INFO)
        target_logger.disabled = False
        target_logger.addHandler(handler)
        try:
            install_global_log_sanitizer()
            target_logger.info(
                '%s - "%s %s HTTP/1.1" %d',
                "127.0.0.1:50000",
                "GET",
                f"/api/v1/workflow/00000000-0000-0000-0000-000000000001/stream?ticket={raw_ticket}&poll_interval=1",
                200,
            )
            output = buf.getvalue()
            assert raw_ticket not in output, f"Raw SSE ticket leaked in {logger_name} log: {output}"
            assert "ticket=[REDACTED]" in output
        finally:
            target_logger.removeHandler(handler)
            target_logger.setLevel(prev_level)
            target_logger.disabled = prev_disabled


def test_alembic_migration_roundtrip_for_auth_rbac(tmp_path: Path):
    db_file = tmp_path / "alembic_step222.db"
    alembic_cmd = [sys.executable, "-m", "alembic"]
    full_env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}

    up1 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up1.returncode == 0, f"upgrade head failed: {up1.stdout}\n{up1.stderr}"

    conn = sqlite3.connect(db_file)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"users", "project_members", "sse_tickets", "auth_bootstrap_state"}.issubset(tables)
        proj_cols = {row[1] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
        assert "owner_id" in proj_cols
        notif_cols = {row[1] for row in conn.execute("PRAGMA table_info(notifications)").fetchall()}
        assert "recipient_user_id" in notif_cols
        sse_cols = {row[1] for row in conn.execute("PRAGMA table_info(sse_tickets)").fetchall()}
        assert {"token_hash", "user_id", "workflow_run_id", "project_id", "expires_at", "consumed_at"}.issubset(sse_cols)
        # Singleton bootstrap row id=1 must be pre-seeded by migration
        bs_row = conn.execute("SELECT id, admin_user_id, bootstrapped_at FROM auth_bootstrap_state WHERE id = 1").fetchone()
        assert bs_row == (1, None, None)
    finally:
        conn.close()

    down = subprocess.run([*alembic_cmd, "downgrade", "-1"], env=full_env, capture_output=True, text=True, check=False)
    assert down.returncode == 0, f"downgrade -1 failed: {down.stdout}\n{down.stderr}"

    up2 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up2.returncode == 0, f"re-upgrade head failed: {up2.stdout}\n{up2.stderr}"
