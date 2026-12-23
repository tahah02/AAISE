import hmac
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.enums import UserRole
from src.infrastructure.auth import (
    AuthenticatedUser,
    create_access_token,
    ensure_project_access,
    get_current_user,
    hash_password,
    issue_sse_ticket,
    require_roles,
    verify_password,
)
from src.infrastructure.config import settings
from src.infrastructure.db.models import (
    AuthBootstrapStateORM,
    ProjectORM,
    UserORM,
    WorkflowRunORM,
    utc_now,
)
from src.infrastructure.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

_LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_NON_PROD_ENVS = frozenset({"local", "development", "test"})


class BootstrapAdminRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.DEVELOPER


class SSETicketRequest(BaseModel):
    workflow_run_id: uuid.UUID


class UserOut(BaseModel):
    id: str
    username: str
    email: str
    role: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


@router.get("/status")
def auth_status_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    has_users = db.query(UserORM.id).first() is not None
    env = (settings.AAISE_ENV or "development").strip().lower()
    configured_secret = (settings.get_secret("AAISE_BOOTSTRAP_SECRET") or "").strip()
    return {
        "auth_enabled": settings.AAISE_AUTH_ENABLED,
        "needs_bootstrap": settings.AAISE_AUTH_ENABLED and not has_users,
        "requires_bootstrap_secret": bool(configured_secret) or env not in _NON_PROD_ENVS,
    }


@router.post("/bootstrap", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def bootstrap_admin_endpoint(
    req: BootstrapAdminRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    env = (settings.AAISE_ENV or "development").strip().lower()
    configured_secret = (settings.get_secret("AAISE_BOOTSTRAP_SECRET") or "").strip()

    if configured_secret or env not in _NON_PROD_ENVS:
        if not configured_secret:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bootstrap disabled: AAISE_BOOTSTRAP_SECRET must be configured in this environment.",
            )
        provided_secret = (request.headers.get("X-Bootstrap-Secret") or "").strip()
        if not provided_secret or not hmac.compare_digest(provided_secret, configured_secret):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or missing X-Bootstrap-Secret header.",
            )
    else:
        client_host = (request.client.host if request.client else "").strip().lower()
        if client_host not in _LOOPBACK_CLIENTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthenticated bootstrap is restricted to loopback clients.",
            )

    # Multi-process atomic DB lock: SQLite BEGIN IMMEDIATE (before any query) vs PostgreSQL SELECT ... FOR UPDATE
    if db.in_transaction():
        db.rollback()

    bind = db.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    try:
        if is_sqlite:
            sa_conn = db.connection()
            driver_conn = getattr(sa_conn.connection, "driver_connection", None)
            if driver_conn is not None and getattr(driver_conn, "in_transaction", False):
                driver_conn.rollback()
            sa_conn.exec_driver_sql("BEGIN IMMEDIATE")
            state_row = db.query(AuthBootstrapStateORM).filter_by(id=1).first()
        else:
            state_row = db.query(AuthBootstrapStateORM).filter_by(id=1).with_for_update().first()

        if state_row is None:
            state_row = AuthBootstrapStateORM(id=1, admin_user_id=None, bootstrapped_at=None)
            db.add(state_row)
            db.flush()

        if state_row.bootstrapped_at is not None or db.query(UserORM.id).first() is not None:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bootstrap disabled: an administrator already exists.",
            )

        username = req.username.strip()
        email = req.email.strip().lower()
        user = UserORM(
            username=username,
            email=email,
            password_hash=hash_password(req.password),
            role=UserRole.ADMIN.value,
            is_active=True,
            created_by=username,
            updated_by=username,
        )
        db.add(user)
        db.flush()

        # Deterministically backfill owner_id on any pre-existing ownerless projects
        db.execute(
            update(ProjectORM)
            .where(ProjectORM.owner_id.is_(None))
            .values(owner_id=user.id, updated_by=username)
        )
        state_row.admin_user_id = user.id
        state_row.bootstrapped_at = utc_now()
        state_row.updated_by = username
        db.commit()
        db.refresh(user)
    except HTTPException:
        raise
    except IntegrityError as exc:
        db.rollback()
        already_bootstrapped = (
            db.query(UserORM.id).first() is not None
            or db.query(AuthBootstrapStateORM.bootstrapped_at)
            .filter(AuthBootstrapStateORM.id == 1, AuthBootstrapStateORM.bootstrapped_at.is_not(None))
            .first()
            is not None
        )
        if already_bootstrapped:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bootstrap disabled: an administrator already exists.",
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise

    token = create_access_token(user_id=user.id, username=user.username, role=user.role)
    return TokenResponse(
        access_token=token,
        user=UserOut(
            id=str(user.id),
            username=user.username,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
        ),
    )


@router.post("/login", response_model=TokenResponse)
def login_endpoint(
    req: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    username = req.username.strip()
    user = db.query(UserORM).filter_by(username=username, is_active=True).first()
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(user_id=user.id, username=user.username, role=user.role)
    return TokenResponse(
        access_token=token,
        user=UserOut(
            id=str(user.id),
            username=user.username,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
        ),
    )


@router.get("/me", response_model=UserOut)
def get_me_endpoint(current_user: AuthenticatedUser = Depends(get_current_user)) -> UserOut:
    return UserOut(
        id=str(current_user.id or uuid.UUID(int=0)),
        username=current_user.username,
        email=current_user.email,
        role=current_user.role.value,
        is_active=True,
    )


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(
    req: CreateUserRequest,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserOut:
    username = req.username.strip()
    email = req.email.strip().lower()
    if db.query(UserORM).filter((UserORM.username == username) | (UserORM.email == email)).first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username or email already exists.")

    user = UserORM(
        username=username,
        email=email,
        password_hash=hash_password(req.password),
        role=req.role.value,
        is_active=True,
        created_by=current_user.username,
        updated_by=current_user.username,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserOut(
        id=str(user.id),
        username=user.username,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
    )


@router.get("/users", response_model=list[UserOut])
def list_users_endpoint(
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> list[UserOut]:
    rows = db.query(UserORM).order_by(UserORM.username.asc()).all()
    return [
        UserOut(
            id=str(u.id),
            username=u.username,
            email=u.email,
            role=u.role,
            is_active=u.is_active,
        )
        for u in rows
    ]


@router.post("/sse-ticket")
def issue_sse_ticket_endpoint(
    req: SSETicketRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = db.query(WorkflowRunORM).filter_by(id=req.workflow_run_id).first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    ensure_project_access(db, current_user, run.project_id)

    if current_user.is_bypass or current_user.id is None:
        return {"ticket": "local-bypass", "expires_in_seconds": settings.AAISE_SSE_TICKET_TTL_SECONDS}
    ticket = issue_sse_ticket(
        db,
        user_id=current_user.id,
        workflow_run_id=run.id,
        project_id=run.project_id,
        actor_username=current_user.username,
    )
    return {"ticket": ticket, "expires_in_seconds": settings.AAISE_SSE_TICKET_TTL_SECONDS}
