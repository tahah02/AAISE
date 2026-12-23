"""Built-in HS256 JWT authentication, PBKDF2 password hashing, RBAC, project isolation, and DB-backed SSE tickets."""

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, HTTPException, Path, Query, Request, status
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from src.domain.enums import UserRole
from src.infrastructure.config import settings
from src.infrastructure.db.models import ProjectMemberORM, ProjectORM, SSETicketORM, UserORM
from src.infrastructure.db.session import get_db

_PBKDF2_ITERATIONS = 600_000
_MIN_JWT_SECRET_BYTES = 32
_MAX_IAT_CLOCK_SKEW_SECONDS = 60
_NON_PROD_ENVS = frozenset({"local", "development", "test"})


@dataclass(frozen=True)
class AuthenticatedUser:
    id: uuid.UUID | None
    username: str
    email: str
    role: UserRole
    is_bypass: bool = False


def validate_auth_startup_config() -> None:
    """Fail-closed startup validation for staging/production auth and bootstrap configuration."""
    env = (settings.AAISE_ENV or "development").strip().lower()
    if env not in _NON_PROD_ENVS:
        if not settings.AAISE_AUTH_ENABLED:
            raise RuntimeError(
                f"Startup refused (fail-closed): AAISE_AUTH_ENABLED=false is forbidden in AAISE_ENV='{env}'."
            )
        bootstrap_secret = (settings.get_secret("AAISE_BOOTSTRAP_SECRET") or "").strip()
        if not bootstrap_secret:
            raise RuntimeError(
                f"Startup refused (fail-closed): AAISE_BOOTSTRAP_SECRET is required in AAISE_ENV='{env}'."
            )


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def hash_password(password: str, *, iterations: int = _PBKDF2_ITERATIONS) -> str:
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_b64, hash_b64 = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(hash_b64)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _get_jwt_secret_bytes() -> bytes:
    raw = settings.get_secret("AAISE_JWT_SECRET") or ""
    raw_bytes = raw.encode("utf-8")
    if len(raw_bytes) < _MIN_JWT_SECRET_BYTES or len(set(raw_bytes)) < 8:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "Authentication misconfigured: AAISE_JWT_SECRET must be a CSPRNG secret of at least 32 random bytes "
                '(generate with: python -c "import secrets; print(secrets.token_urlsafe(48))").'
            ),
        )
    return raw_bytes


def create_access_token(
    *,
    user_id: uuid.UUID,
    username: str,
    role: UserRole | str,
    expires_minutes: int | None = None,
) -> str:
    secret = _get_jwt_secret_bytes()
    now = int(time.time())
    ttl_mins = expires_minutes if expires_minutes is not None else settings.AAISE_JWT_EXPIRE_MINUTES
    ttl_secs = min(max(60, int(ttl_mins) * 60), max(60, int(settings.AAISE_JWT_MAX_TTL_SECONDS)))
    role_val = role.value if isinstance(role, UserRole) else str(role).upper()

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": settings.AAISE_JWT_ISSUER,
        "aud": settings.AAISE_JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "sub": str(user_id),
        "username": username,
        "role": role_val,
        "iat": now,
        "exp": now + ttl_secs,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any]:
    secret = _get_jwt_secret_bytes()
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.")
    h_b64, p_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64))
        payload = json.loads(_b64url_decode(p_b64))
        provided_sig = _b64url_decode(sig_b64)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed authentication token.") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unsupported JWT algorithm.")

    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature.")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload.")

    if payload.get("iss") != settings.AAISE_JWT_ISSUER:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token issuer.")
    if payload.get("aud") != settings.AAISE_JWT_AUDIENCE:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token audience.")
    jti_raw = payload.get("jti")
    if not isinstance(jti_raw, str) or not jti_raw.strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token jti.")
    try:
        uuid.UUID(jti_raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token jti format.") from exc

    now = int(time.time())
    iat = payload.get("iat")
    exp = payload.get("exp")
    if not isinstance(iat, (int, float)) or not isinstance(exp, (int, float)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token timestamps.")
    if int(iat) > now + _MAX_IAT_CLOCK_SKEW_SECONDS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token issued-at timestamp is in the future.")
    if now >= int(exp):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication token expired.")
    if (int(exp) - int(iat)) > max(60, int(settings.AAISE_JWT_MAX_TTL_SECONDS)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expiry exceeds maximum allowed TTL.")

    return payload


def _hash_sse_ticket(raw_ticket: str) -> str:
    return hashlib.sha256(raw_ticket.encode("utf-8")).hexdigest()


def prune_expired_sse_tickets(db: Session, *, now: datetime | None = None) -> int:
    now_utc = now or datetime.now(UTC)
    res = db.execute(delete(SSETicketORM).where(SSETicketORM.expires_at <= now_utc))
    return int(getattr(res, "rowcount", 0) or 0)


def issue_sse_ticket(
    db: Session,
    *,
    user_id: uuid.UUID,
    workflow_run_id: uuid.UUID,
    project_id: uuid.UUID,
    actor_username: str,
    ttl_seconds: int | None = None,
) -> str:
    """Issue a DB-backed, workflow-bound, single-use SSE ticket (only SHA-256 hash is stored)."""
    now = datetime.now(UTC)
    prune_expired_sse_tickets(db, now=now)

    ttl = max(5, int(ttl_seconds if ttl_seconds is not None else settings.AAISE_SSE_TICKET_TTL_SECONDS))
    raw_ticket = secrets.token_urlsafe(32)
    ticket_row = SSETicketORM(
        token_hash=_hash_sse_ticket(raw_ticket),
        user_id=user_id,
        workflow_run_id=workflow_run_id,
        project_id=project_id,
        expires_at=now + timedelta(seconds=ttl),
        created_by=actor_username,
        updated_by=actor_username,
    )
    db.add(ticket_row)
    db.commit()
    return raw_ticket


def consume_sse_ticket(
    db: Session,
    *,
    raw_ticket: str,
    workflow_run_id: uuid.UUID,
) -> uuid.UUID | None:
    """Atomically consume a workflow-bound SSE ticket once; returns user_id or None."""
    now = datetime.now(UTC)
    token_hash = _hash_sse_ticket(raw_ticket)
    row = (
        db.query(SSETicketORM)
        .filter(
            SSETicketORM.token_hash == token_hash,
            SSETicketORM.workflow_run_id == workflow_run_id,
            SSETicketORM.consumed_at.is_(None),
            SSETicketORM.expires_at > now,
        )
        .first()
    )
    if row is None:
        return None

    res = db.execute(
        update(SSETicketORM)
        .where(
            SSETicketORM.id == row.id,
            SSETicketORM.workflow_run_id == workflow_run_id,
            SSETicketORM.consumed_at.is_(None),
            SSETicketORM.expires_at > now,
        )
        .values(consumed_at=now)
    )
    db.commit()
    if getattr(res, "rowcount", 0) != 1:
        return None
    return row.user_id


def _load_active_user(db: Session, user_id: uuid.UUID) -> AuthenticatedUser:
    row = db.query(UserORM).filter_by(id=user_id, is_active=True).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account inactive or not found.")
    try:
        role = UserRole(str(row.role).upper())
    except ValueError:
        role = UserRole.VIEWER
    return AuthenticatedUser(id=row.id, username=row.username, email=row.email, role=role)


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if not settings.AAISE_AUTH_ENABLED:
        return AuthenticatedUser(
            id=None,
            username="local-admin",
            email="local@localhost",
            role=UserRole.ADMIN,
            is_bypass=True,
        )

    auth_header = request.headers.get("Authorization") or ""
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required (missing Bearer token).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = auth_header.removeprefix("Bearer ").strip()
    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(str(payload.get("sub", "")))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.") from exc
    return _load_active_user(db, user_id)


def get_sse_user(
    request: Request,
    run_id: uuid.UUID = Path(...),
    ticket: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if not settings.AAISE_AUTH_ENABLED:
        return AuthenticatedUser(
            id=None,
            username="local-admin",
            email="local@localhost",
            role=UserRole.ADMIN,
            is_bypass=True,
        )

    auth_header = request.headers.get("Authorization") or ""
    if auth_header.startswith("Bearer "):
        return get_current_user(request, db=db)

    if ticket:
        user_id = consume_sse_ticket(db, raw_ticket=ticket, workflow_run_id=run_id)
        if user_id is not None:
            return _load_active_user(db, user_id)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid Bearer token or workflow-bound single-use SSE ticket required.",
    )


def require_roles(*allowed_roles: UserRole) -> Callable[..., AuthenticatedUser]:
    allowed_set = set(allowed_roles)

    def _checker(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.is_bypass or user.role in allowed_set:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.role.value}' is not permitted to perform this operation.",
        )

    return _checker


def resolve_user_arg(user: Any) -> AuthenticatedUser:
    """Resolve FastAPI Depends(...) default safely when route functions are invoked directly in unit tests."""
    if isinstance(user, AuthenticatedUser):
        return user
    if not settings.AAISE_AUTH_ENABLED:
        return AuthenticatedUser(
            id=None,
            username="local-admin",
            email="local@localhost",
            role=UserRole.ADMIN,
            is_bypass=True,
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
    )


def get_accessible_project_ids(db: Session, user: AuthenticatedUser) -> set[uuid.UUID] | None:
    """Return None for ADMIN/bypass (all projects), or exact set of owned + assigned project IDs."""
    resolved = resolve_user_arg(user)
    if resolved.is_bypass or resolved.role == UserRole.ADMIN or resolved.id is None:
        return None
    owned = {row[0] for row in db.query(ProjectORM.id).filter(ProjectORM.owner_id == resolved.id).all()}
    member_of = {
        row[0] for row in db.query(ProjectMemberORM.project_id).filter(ProjectMemberORM.user_id == resolved.id).all()
    }
    return owned | member_of


def ensure_project_access(db: Session, user: AuthenticatedUser, project_id: uuid.UUID) -> None:
    resolved = resolve_user_arg(user)
    if resolved.is_bypass or resolved.role == UserRole.ADMIN or resolved.id is None:
        return
    proj = db.query(ProjectORM).filter_by(id=project_id).first()
    if proj is not None and proj.owner_id == resolved.id:
        return
    membership = db.query(ProjectMemberORM).filter_by(project_id=project_id, user_id=resolved.id).first()
    if membership is not None:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this project.",
    )
