import io
import logging
import os
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any

from src.infrastructure.orchestration.approval_engine import ApprovalEngine

logger = logging.getLogger(__name__)

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from src.domain.enums import RepositoryType, UserRole
from src.infrastructure.auth import (
    AuthenticatedUser,
    ensure_project_access,
    get_accessible_project_ids,
    get_current_user,
    require_roles,
    resolve_user_arg,
)
from src.infrastructure.config import settings
from src.infrastructure.db.models import (
    ConversationORM,
    HumanApprovalORM,
    MessageORM,
    ProjectAgentConfigORM,
    ProjectMemberORM,
    ProjectORM,
    UserORM,
    WorkflowCheckpointORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import get_db
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService


def _enforce_project_path_access(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    raw_pid = request.path_params.get("project_id")
    if raw_pid:
        try:
            ensure_project_access(db, current_user, uuid.UUID(str(raw_pid)))
        except ValueError:
            pass


router = APIRouter(
    prefix="/projects",
    tags=["projects"],
    dependencies=[Depends(_enforce_project_path_access)],
)


class ProjectItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None = None
    target_framework: str
    status: str
    git_remote_url: str | None = None
    current_branch: str | None = "develop"


class CreateProjectRequest(BaseModel):
    name: str
    description: str | None = None
    target_framework: str = "UNSPECIFIED"
    custom_workspace_path: str | None = None
    git_remote_url: str | None = None
    agent_toggles: dict[str, bool] | None = None


def get_default_agent_specs() -> list[dict[str, object]]:
    assignments = getattr(settings.llm_config, "agent_assignments", {})

    def _get_prov_model(agent_key: str, fallback_prov: str, fallback_model: str) -> tuple[str, str]:
        assign = assignments.get(agent_key)
        if assign:
            prov = (
                assign.provider.value if hasattr(assign.provider, "value") else str(assign.provider)
            )
            return prov, assign.model
        return fallback_prov, fallback_model

    meta = [
        (
            "AGENT_1",
            "Agent 1: Documentation Reviewer",
            True,
            True,
            "bedrock",
            "global.anthropic.claude-sonnet-4-6",
        ),
        (
            "AGENT_2",
            "Agent 2: Mock Vendor API Developer",
            False,
            True,
            "bedrock",
            "global.anthropic.claude-sonnet-4-6",
        ),
        ("AGENT_3", "Agent 3: Main Coding Agent", True, True, "bedrock", "global.anthropic.claude-sonnet-4-6"),
        (
            "AGENT_4",
            "Agent 4: Independent QA Engineer",
            False,
            True,
            "bedrock",
            "global.anthropic.claude-sonnet-4-6",
        ),
        ("AGENT_5", "Agent 5: Security Reviewer", False, True, "bedrock", "global.anthropic.claude-sonnet-4-6"),
    ]

    return [
        {
            "agent_type": k,
            "agent_name": name,
            "is_mandatory": is_mand,
            "default_enabled": def_en,
            "default_provider": _get_prov_model(k, fb_p, fb_m)[0],
            "default_model": _get_prov_model(k, fb_p, fb_m)[1],
        }
        for k, name, is_mand, def_en, fb_p, fb_m in meta
    ]


def ensure_project_agent_configs(
    project_id: uuid.UUID, db: Session, agent_toggles: dict[str, bool] | None = None
) -> list[ProjectAgentConfigORM]:
    existing_configs = db.query(ProjectAgentConfigORM).filter_by(project_id=project_id).all()
    existing_by_type = {c.agent_type.upper(): c for c in existing_configs}

    result = []
    created_any = False
    specs = get_default_agent_specs()

    for spec in specs:
        key = str(spec["agent_type"])
        orm = existing_by_type.get(key)
        if not orm:
            for ex_key, ex_orm in existing_by_type.items():
                if (
                    key in ex_key
                    or (key == "AGENT_1" and "DOC" in ex_key)
                    or (key == "AGENT_2" and "MOCK" in ex_key)
                    or (key == "AGENT_3" and "MAIN" in ex_key)
                    or (key == "AGENT_4" and "QA" in ex_key)
                    or (key == "AGENT_5" and "SEC" in ex_key)
                ):
                    orm = ex_orm
                    break

        if not orm:
            is_enabled = spec["default_enabled"]
            if agent_toggles:
                if key == "AGENT_1":
                    is_enabled = agent_toggles.get(
                        "agent1", agent_toggles.get("agent1_enabled", spec["default_enabled"])
                    )
                elif key == "AGENT_2":
                    is_enabled = agent_toggles.get(
                        "agent2", agent_toggles.get("agent2_enabled", spec["default_enabled"])
                    )
                elif key == "AGENT_3":
                    is_enabled = agent_toggles.get(
                        "agent3", agent_toggles.get("agent3_enabled", spec["default_enabled"])
                    )
                elif key == "AGENT_4":
                    is_enabled = agent_toggles.get(
                        "agent4", agent_toggles.get("agent4_enabled", spec["default_enabled"])
                    )
                elif key == "AGENT_5":
                    is_enabled = agent_toggles.get(
                        "agent5", agent_toggles.get("agent5_enabled", spec["default_enabled"])
                    )
            if spec["is_mandatory"] and not is_enabled:
                raise HTTPException(
                    status_code=400,
                    detail=f"{key} is mandatory and cannot be disabled.",
                )

            orm = ProjectAgentConfigORM(
                project_id=project_id,
                agent_type=key,
                is_enabled=is_enabled,
                provider=spec["default_provider"],
                model_name=spec["default_model"],
            )
            db.add(orm)
            created_any = True
        result.append(orm)

    if created_any:
        db.commit()
        for r in result:
            db.refresh(r)

    return result


@router.get("", response_model=list[ProjectItem])
def list_projects(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectItem]:
    accessible_ids = get_accessible_project_ids(db, current_user)
    query = db.query(ProjectORM)
    if accessible_ids is not None:
        if not accessible_ids:
            return []
        query = query.filter(ProjectORM.id.in_(accessible_ids))
    projects = query.order_by(ProjectORM.created_at.desc()).all()
    git_service = GitService(db=db)
    return [
        ProjectItem(
            id=p.id,
            name=p.name,
            description=p.description,
            target_framework=p.target_framework,
            status=p.status,
            git_remote_url=getattr(p, "git_remote_url", None),
            current_branch="develop" if (Path(git_service.get_repository_path(p.id, RepositoryType.CHANNEL_APP)) / ".git").exists() else None,
        )
        for p in projects
    ]


@router.post("", response_model=ProjectItem, status_code=status.HTTP_201_CREATED)
def create_project(
    req: CreateProjectRequest,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> ProjectItem:
    if req.git_remote_url and req.git_remote_url.strip():
        from src.application.guardrails.high_risk_guard import HighRiskGuard

        allowed, reason = HighRiskGuard.validate_git_remote_url(req.git_remote_url.strip())
        if not allowed:
            raise HTTPException(status_code=400, detail=reason or "Invalid git_remote_url")

    validated_custom_ws: str | None = None
    if req.custom_workspace_path and req.custom_workspace_path.strip():
        raw_ws = req.custom_workspace_path.strip()
        if ".." in Path(raw_ws).parts:
            raise HTTPException(status_code=400, detail="custom_workspace_path cannot contain parent traversal ('..').")
        workspace_root = Path(os.getenv("AAISE_WORKSPACE_ROOT", "./workspace")).resolve()
        candidate_ws = Path(raw_ws)
        resolved_ws = (workspace_root / candidate_ws).resolve() if not candidate_ws.is_absolute() else candidate_ws.resolve()
        if resolved_ws == workspace_root or not resolved_ws.is_relative_to(workspace_root):
            raise HTTPException(
                status_code=400,
                detail=f"custom_workspace_path must reside inside the configured workspace root '{workspace_root}'.",
            )
        validated_custom_ws = str(resolved_ws)

    if req.agent_toggles:
        for mand_key, aliases in (("AGENT_1", ("agent1", "agent1_enabled")), ("AGENT_3", ("agent3", "agent3_enabled"))):
            for alias in aliases:
                if alias in req.agent_toggles and req.agent_toggles[alias] is False:
                    raise HTTPException(status_code=400, detail=f"{mand_key} is mandatory and cannot be disabled.")

    actor = resolve_user_arg(current_user)
    project = ProjectORM(
        name=req.name,
        description=req.description,
        target_framework=req.target_framework,
        status="ACTIVE",
        git_remote_url=req.git_remote_url.strip() if req.git_remote_url and req.git_remote_url.strip() else None,
        custom_workspace_path=validated_custom_ws,
        owner_id=actor.id,
        created_by=actor.username,
        updated_by=actor.username,
    )

    db.add(project)

    db.flush()

    db.commit()

    db.refresh(project)

    ensure_project_agent_configs(project.id, db, req.agent_toggles)

    git_service = GitService(db=db)
    channel_dir = git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP)
    Path(channel_dir).mkdir(parents=True, exist_ok=True)

    return ProjectItem(
        id=project.id,
        name=project.name,
        description=project.description,
        target_framework=project.target_framework,
        status=project.status,
        git_remote_url=project.git_remote_url,
        current_branch=None,
    )


class AssignProjectMemberRequest(BaseModel):
    user_id: uuid.UUID
    role: UserRole = UserRole.DEVELOPER


@router.post("/{project_id}/members", status_code=status.HTTP_201_CREATED)
def assign_project_member(
    project_id: uuid.UUID,
    req: AssignProjectMemberRequest,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    target_user = db.query(UserORM).filter_by(id=req.user_id, is_active=True).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    existing = db.query(ProjectMemberORM).filter_by(project_id=project_id, user_id=req.user_id).first()
    if existing:
        existing.role = req.role.value
        existing.updated_by = current_user.username
    else:
        db.add(
            ProjectMemberORM(
                project_id=project_id,
                user_id=req.user_id,
                role=req.role.value,
                created_by=current_user.username,
                updated_by=current_user.username,
            )
        )
    db.commit()
    return {"project_id": str(project_id), "user_id": str(req.user_id), "role": req.role.value}


@router.get("/{project_id}/members")
def list_project_members(
    project_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    ensure_project_access(db, current_user, project_id)
    rows = (
        db.query(ProjectMemberORM, UserORM)
        .join(UserORM, UserORM.id == ProjectMemberORM.user_id)
        .filter(ProjectMemberORM.project_id == project_id)
        .order_by(UserORM.username.asc())
        .all()
    )
    return [
        {
            "project_id": str(project_id),
            "user_id": str(user.id),
            "username": user.username,
            "email": user.email,
            "role": member.role,
        }
        for member, user in rows
    ]


@router.delete("/{project_id}/members/{member_user_id}")
def remove_project_member(
    project_id: uuid.UUID,
    member_user_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ensure_project_access(db, current_user, project_id)
    existing = (
        db.query(ProjectMemberORM)
        .filter_by(project_id=project_id, user_id=member_user_id)
        .first()
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="Project member not found.")
    db.delete(existing)
    db.commit()
    return {"status": "REMOVED", "project_id": str(project_id), "user_id": str(member_user_id)}


@router.delete("/{project_id}", status_code=status.HTTP_200_OK)
def delete_project(
    project_id: uuid.UUID,
    confirm: bool = False,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not confirm:
        raise HTTPException(
            status_code=403,
            detail="Explicit human confirmation required for irreversible project deletion (pass ?confirm=true).",
        )

    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        from src.domain.workspace_utils import MARKER_FILENAME

        git_service = GitService(db=db)
        base_ws_root = git_service.base_workspace_dir.resolve()
        repo_dir = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP)).resolve()
        ws_dir = repo_dir.parent if repo_dir.name in ("channel-app", "mock-vendor-api") else repo_dir
        marker_file = ws_dir / MARKER_FILENAME
        is_owned_by_project = (
            marker_file.exists()
            and marker_file.read_text(encoding="utf-8").strip() == str(project.id)
        )
        is_uuid_subdir = ws_dir.name == str(project.id)
        if (
            ws_dir.exists()
            and ws_dir.is_dir()
            and ws_dir != base_ws_root
            and ws_dir.is_relative_to(base_ws_root)
            and (is_owned_by_project or is_uuid_subdir)
        ):
            shutil.rmtree(ws_dir, ignore_errors=True)
    except OSError as e:
        logger.warning(f"Could not delete workspace directory for project {project_id}: {e}")

    db.delete(project)
    db.commit()

    return {"status": "DELETED", "project_id": str(project_id)}


@router.get("/{project_id}/branches")
def get_project_branches(project_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    git_service = GitService(db=db)
    channel_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    if not (channel_path / ".git").exists():
        return {
            "project_id": str(project.id),
            "branches": [],
            "current_branch": None,
        }

    raw_branches = git_service.get_all_branches(project.id, RepositoryType.CHANNEL_APP)
    # Filter out internal ephemeral agent scratch branches
    clean_branches = [
        b for b in raw_branches
        if not b.startswith("feature/channel-app-") and not b.startswith("feature/mock-apis-")
    ]

    current_branch = git_service.get_current_branch(project.id, RepositoryType.CHANNEL_APP)

    if current_branch and current_branch.startswith("feature/") and "develop" in clean_branches:
        try:
            git_service.checkout_branch(project.id, RepositoryType.CHANNEL_APP, "develop")
            current_branch = "develop"
        except Exception as exc:  # noqa: BLE001 - fallback branch display if checkout unavailable
            logger.debug("Could not auto-checkout develop branch for %s: %s", project.id, exc)
    elif current_branch and current_branch not in clean_branches:
        current_branch = clean_branches[0] if clean_branches else None

    return {
        "project_id": str(project.id),
        "branches": clean_branches,
        "current_branch": current_branch if clean_branches else None,
    }


@router.get("/{project_id}/diff")
def get_project_diff(project_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    git_service = GitService(db=db)
    channel_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    if not (channel_path / ".git").exists():
        return {
            "project_id": str(project.id),
            "diff": "",
        }

    diff = git_service.get_diff(project.id, RepositoryType.CHANNEL_APP)

    return {
        "project_id": str(project.id),
        "diff": diff,
    }


@router.get("/{project_id}/download")
def download_project_codebase(project_id: uuid.UUID, db: Session = Depends(get_db)) -> StreamingResponse:

    project = db.query(ProjectORM).filter_by(id=project_id).first()

    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    git_service = GitService(db=db)

    from src.domain.workspace_utils import resolve_project_workspace

    workspace_path = resolve_project_workspace(
        project.id, project_name=project.name, db=db, base_dir=git_service.base_workspace_dir
    )
    channel_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))

    if not channel_path.exists() and not workspace_path.exists():
        raise HTTPException(status_code=404, detail="Project repository files not found on disk.")

    base_to_walk = workspace_path if workspace_path.exists() else channel_path

    from src.application.guardrails.high_risk_guard import HighRiskGuard

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for root, dirs, files in os.walk(base_to_walk):
            dirs[:] = [
                d
                for d in dirs
                if d not in [".git", "bin", "obj", "__pycache__", "node_modules", ".vs", ".next"]
            ]
            for file in files:
                full_path = Path(root) / file
                archive_name = full_path.relative_to(base_to_walk)
                try:
                    HighRiskGuard.validate_sensitive_file_access(base_to_walk, str(archive_name))
                except PermissionError:
                    continue
                zip_file.write(full_path, arcname=str(archive_name))

    zip_buffer.seek(0)

    clean_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in project.name).strip("_")

    filename = f"{clean_name or 'project'}-codebase.zip"

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{project_id}/file")
def get_project_file_content(project_id: uuid.UUID, path: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    from src.application.guardrails.high_risk_guard import HighRiskGuard
    from src.domain.workspace_utils import resolve_project_workspace

    project = db.query(ProjectORM).filter_by(id=project_id).first()
    workspace_dir = resolve_project_workspace(
        project_id, project_name=project.name if project else None, db=db
    )
    clean_path = path.lstrip("/\\")

    try:
        full_path = HighRiskGuard.validate_sensitive_file_access(workspace_dir, clean_path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {clean_path}")

    try:
        content = full_path.read_text(encoding="utf-8")

    except UnicodeDecodeError:
        content = "[Binary or unreadable file content]"

    return {
        "project_id": str(project_id),
        "file_path": clean_path,
        "content": content,
    }


class UpdateAgentsRequest(BaseModel):
    agent1_enabled: bool | None = None
    agent2_enabled: bool | None = None
    agent3_enabled: bool | None = None
    agent4_enabled: bool | None = None
    agent5_enabled: bool | None = None
    toggles: dict[str, bool] | None = None
    agents: list[dict[str, object]] | None = None


def _format_agents_response(
    project_id: uuid.UUID, configs: list[ProjectAgentConfigORM]
) -> dict[str, object]:
    by_type = {}
    for c in configs:
        atype = str(c.agent_type).upper()
        if "MOCK" in atype or "AGENT_2" in atype or "AGENT2" in atype:
            by_type["AGENT_2"] = c
        elif "QA" in atype or "AGENT_4" in atype or "AGENT4" in atype:
            by_type["AGENT_4"] = c
        elif "SEC" in atype or "AGENT_5" in atype or "AGENT5" in atype:
            by_type["AGENT_5"] = c
        elif "DOC" in atype or "AGENT_1" in atype or "AGENT1" in atype:
            by_type["AGENT_1"] = c
        elif "MAIN" in atype or "AGENT_3" in atype or "AGENT3" in atype:
            by_type["AGENT_3"] = c

    agents_list = []
    for spec in get_default_agent_specs():
        key = str(spec["agent_type"])
        cfg = by_type.get(key)
        is_en = cfg.is_enabled if cfg else spec["default_enabled"]
        prov = cfg.provider if cfg else spec["default_provider"]
        model = cfg.model_name if cfg else spec["default_model"]

        agents_list.append(
            {
                "agent_type": key,
                "agent_name": spec["agent_name"],
                "is_mandatory": spec["is_mandatory"],
                "is_enabled": is_en,
                "provider": prov,
                "model_name": model,
            }
        )

    return {
        "project_id": str(project_id),
        "agents": agents_list,
        "toggles": {
            "agent1": by_type["AGENT_1"].is_enabled if "AGENT_1" in by_type else True,
            "agent2": by_type["AGENT_2"].is_enabled if "AGENT_2" in by_type else True,
            "agent3": by_type["AGENT_3"].is_enabled if "AGENT_3" in by_type else True,
            "agent4": by_type["AGENT_4"].is_enabled if "AGENT_4" in by_type else True,
            "agent5": by_type["AGENT_5"].is_enabled if "AGENT_5" in by_type else True,
        },
    }


@router.get("/{project_id}/agents")
@router.get("/{project_id}/agent-configs")
def get_project_agents(project_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    configs = ensure_project_agent_configs(project_id, db)
    return _format_agents_response(project_id, configs)


@router.put("/{project_id}/agents")
@router.put("/{project_id}/agent-configs")
def update_project_agents(
    project_id: uuid.UUID,
    req: UpdateAgentsRequest,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    configs = ensure_project_agent_configs(project_id, db)

    toggles_to_apply = {}
    if req.agent1_enabled is not None:
        toggles_to_apply["AGENT_1"] = req.agent1_enabled
    if req.agent2_enabled is not None:
        toggles_to_apply["AGENT_2"] = req.agent2_enabled
    if req.agent3_enabled is not None:
        toggles_to_apply["AGENT_3"] = req.agent3_enabled
    if req.agent4_enabled is not None:
        toggles_to_apply["AGENT_4"] = req.agent4_enabled
    if req.agent5_enabled is not None:
        toggles_to_apply["AGENT_5"] = req.agent5_enabled
    if req.toggles:
        if "agent1" in req.toggles:
            toggles_to_apply["AGENT_1"] = req.toggles["agent1"]
        if "agent2" in req.toggles:
            toggles_to_apply["AGENT_2"] = req.toggles["agent2"]
        if "agent3" in req.toggles:
            toggles_to_apply["AGENT_3"] = req.toggles["agent3"]
        if "agent4" in req.toggles:
            toggles_to_apply["AGENT_4"] = req.toggles["agent4"]
        if "agent5" in req.toggles:
            toggles_to_apply["AGENT_5"] = req.toggles["agent5"]

    for mand_key in ("AGENT_1", "AGENT_3"):
        if toggles_to_apply.get(mand_key) is False:
            raise HTTPException(
                status_code=400,
                detail=f"{mand_key} is mandatory and cannot be disabled.",
            )

    for c in configs:
        atype = str(c.agent_type).upper()
        for key, val in toggles_to_apply.items():
            if (
                key in atype
                or (key == "AGENT_1" and "DOC" in atype)
                or (key == "AGENT_2" and "MOCK" in atype)
                or (key == "AGENT_3" and "MAIN" in atype)
                or (key == "AGENT_4" and "QA" in atype)
                or (key == "AGENT_5" and "SEC" in atype)
            ):
                c.is_enabled = val

    db.commit()
    for c in configs:
        db.refresh(c)
    return _format_agents_response(project_id, configs)


class UpdateAgentConfigRequest(BaseModel):
    is_enabled: bool | None = None
    provider: str | None = None
    model_id: str | None = None
    model_name: str | None = None


@router.put("/{project_id}/agent-configs/{agent_id}")
def update_project_agent_config(
    project_id: uuid.UUID,
    agent_id: str,
    req: UpdateAgentConfigRequest,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    configs = ensure_project_agent_configs(project_id, db)
    target = None
    norm_id = agent_id.upper()
    for c in configs:
        atype = str(c.agent_type).upper()
        if norm_id in atype or (norm_id in ("AGENT2", "AGENT_2", "MOCK") and "MOCK" in atype) or norm_id in ("AGENT4", "AGENT_4", "QA") and "QA" in atype or norm_id in ("AGENT5", "AGENT_5", "SEC") and "SEC" in atype or norm_id in ("AGENT1", "AGENT_1", "DOC") and "DOC" in atype or norm_id in ("AGENT3", "AGENT_3", "MAIN") and "MAIN" in atype:
            target = c
            break

    if target:
        if req.is_enabled is not None:
            atype_upper = str(target.agent_type).upper()
            if req.is_enabled is False and (
                "AGENT_1" in atype_upper or "DOC" in atype_upper or "AGENT_3" in atype_upper or "MAIN" in atype_upper
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"{target.agent_type} is mandatory and cannot be disabled.",
                )
            target.is_enabled = req.is_enabled
        if req.provider is not None:
            target.provider = req.provider
        if req.model_name is not None:
            target.model_name = req.model_name
        elif req.model_id is not None:
            target.model_name = req.model_id
        db.commit()
        db.refresh(target)
        return {
            "agent_type": target.agent_type,
            "is_enabled": target.is_enabled,
            "provider": target.provider,
            "model_name": target.model_name,
        }
    raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")


@router.get("/{project_id}/approvals/pending")
def get_pending_approvals(project_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    pending = (
        db.query(HumanApprovalORM)
        .join(WorkflowRunORM, HumanApprovalORM.workflow_run_id == WorkflowRunORM.id)
        .filter(
            WorkflowRunORM.project_id == project_id,
            HumanApprovalORM.status == "PENDING",
        )
        .order_by(HumanApprovalORM.requested_at.desc())
        .all()
    )
    return [
        {
            "id": str(a.id),
            "workflow_run_id": str(a.workflow_run_id),
            "gate_type": a.gate_type,
            "status": a.status,
            "requested_at": a.requested_at.isoformat() if a.requested_at else None,
        }
        for a in pending
    ]


@router.get("/{project_id}/messages")
def get_project_messages(project_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:

    project = db.query(ProjectORM).filter_by(id=project_id).first()

    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    messages: list[dict[str, Any]] = []

    runs = (
        db.query(WorkflowRunORM)
        .filter_by(project_id=project_id)
        .order_by(WorkflowRunORM.created_at.asc())
        .all()
    )

    from src.domain.workspace_utils import resolve_project_workspace

    workspace_dir = resolve_project_workspace(project.id, project_name=project.name, db=db)

    tdd_file = workspace_dir / "docs" / "TECHNICAL_DESIGN.md"

    channel_dir = workspace_dir / "channel-app"

    specs_on_disk = tdd_file.exists()

    has_code_on_disk = False

    if channel_dir.exists():
        skip_dirs = {".git", "node_modules", ".next", "bin", "obj", "__pycache__", ".vs"}

        for root, dirs, walk_files in os.walk(channel_dir):
            dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".")]

            for fname in walk_files:
                if Path(fname).suffix in (".cs", ".csproj", ".py", ".ts", ".tsx", ".js"):
                    has_code_on_disk = True

                    break

            if has_code_on_disk:
                break

    sender_names = {
        "user": "You",
        "agent1": "Agent 1: Documentation Reviewer",
        "agent2": "Agent 2: Mock API Developer",
        "agent3": "Agent 3: Main Coding Agent",
        "agent4": "Agent 4: Independent QA",
        "agent5": "Agent 5: Security Reviewer",
        "assistant": "AAISE Platform",
    }

    # Query real interactive messages from MessageORM first
    conv = db.query(ConversationORM).filter_by(project_id=project_id).first()
    db_messages = []
    if conv:
        db_messages = (
            db.query(MessageORM)
            .filter_by(conversation_id=conv.id)
            .order_by(MessageORM.created_at.asc())
            .all()
        )

    if not runs:
        if db_messages:
            formatted = []
            for m in db_messages:
                meta = {}
                if m.metadata_json:
                    try:
                        meta = json.loads(m.metadata_json)
                    except (json.JSONDecodeError, TypeError, ValueError):
                        meta = {}
                formatted.append(
                    {
                        "id": str(m.id),
                        "sender": m.sender_type,
                        "senderName": sender_names.get(m.sender_type, "AAISE Platform"),
                        "timestamp": m.created_at.strftime("%H:%M") if m.created_at else "12:00",
                        "text": m.content,
                        **meta,
                    }
                )
            return {"run_id": None, "messages": formatted, "run_status": None}
        return {"run_id": None, "messages": []}

    latest_run = runs[-1]

    first_run = runs[0]

    run_ids = [r.id for r in runs]

    all_checkpoints = (
        db.query(WorkflowCheckpointORM)
        .filter(WorkflowCheckpointORM.workflow_run_id.in_(run_ids))
        .order_by(WorkflowCheckpointORM.created_at.asc(), WorkflowCheckpointORM.version.asc())
        .all()
    )

    checkpoints = [cp for cp in all_checkpoints if cp.workflow_run_id == latest_run.id]

    user_req = None

    generic_ack_phrases = {
        "Specifications approved. Proceed with full application implementation and build verification.",
        "Continue",
        "continue",
    }

    for cp in all_checkpoints:
        try:
            st = json.loads(cp.state_data)

            req_val = (st.get("user_requirement") or "").strip()

            if req_val and req_val not in generic_ack_phrases and len(req_val) > 30:
                user_req = req_val

                break

        except (json.JSONDecodeError, TypeError, ValueError):
            user_req = user_req or ""

    if not user_req:
        for cp in all_checkpoints:
            try:
                st = json.loads(cp.state_data)

                if st.get("user_requirement"):
                    user_req = st["user_requirement"]

                    break

            except (json.JSONDecodeError, TypeError, ValueError):
                user_req = user_req or ""

    init_time_str = first_run.created_at.strftime("%H:%M") if first_run.created_at else "12:00"
    time_str = latest_run.created_at.strftime("%H:%M") if latest_run.created_at else "12:00"

    # Query real interactive messages from MessageORM first
    conv = db.query(ConversationORM).filter_by(project_id=project_id).first()
    db_messages = []
    if conv:
        db_messages = (
            db.query(MessageORM)
            .filter_by(conversation_id=conv.id)
            .order_by(MessageORM.created_at.asc())
            .all()
        )

    approvals = (
        db.query(HumanApprovalORM)
        .filter_by(workflow_run_id=latest_run.id)
        .order_by(HumanApprovalORM.requested_at.asc())
        .all()
    )

    messages = []
    sender_names = {
        "user": "You",
        "agent1": "Agent 1: Documentation Reviewer",
        "agent2": "Agent 2: Mock API Developer",
        "agent3": "Agent 3: Main Coding Agent",
        "agent4": "Agent 4: Independent QA",
        "agent5": "Agent 5: Security Reviewer",
        "assistant": "AAISE Platform",
    }

    app_map = {str(a.id): a.status for a in approvals}

    if db_messages:
        seen_approval_ids = set()
        for m in db_messages:
            meta = {}
            if m.metadata_json:
                try:
                    meta = json.loads(m.metadata_json)
                except (json.JSONDecodeError, TypeError, ValueError):
                    meta = {}

            app_id = meta.get("approvalId")
            if app_id:
                if app_id in seen_approval_ids:
                    continue
                seen_approval_ids.add(app_id)
                if app_id in app_map:
                    meta["status"] = app_map[app_id]
                    meta["isApproved"] = meta["status"] == "APPROVED"

            messages.append(
                {
                    "id": str(m.id),
                    "sender": m.sender_type,
                    "senderName": sender_names.get(m.sender_type, "AAISE Platform"),
                    "timestamp": m.created_at.strftime("%H:%M") if m.created_at else time_str,
                    "text": m.content,
                    **meta,
                }
            )

        pending_apps = [
            a for a in approvals if str(a.id) not in seen_approval_ids and a.status == "PENDING"
        ]
        if pending_apps:
            latest_app = pending_apps[-1]
            messages.append(
                {
                    "id": f"approval-{latest_app.id}",
                    "sender": "agent1",
                    "senderName": "Agent 1: Documentation Reviewer",
                    "timestamp": time_str,
                    "text": "Human approval required to proceed with code implementation.",
                    "isApprovalCard": True,
                    "approvalRequired": True,
                    "approvalId": str(latest_app.id),
                    "gateType": latest_app.gate_type,
                    "status": latest_app.status,
                    "isApproved": (latest_app.status == "APPROVED"),
                }
            )
    else:
        # Fallback synthetic messages for legacy runs without MessageORM records
        if (not user_req or user_req.strip() in generic_ack_phrases) and specs_on_disk:
            try:
                tdd_content = tdd_file.read_text(encoding="utf-8")
                user_req = (
                    f"Build and implement {project.name} ({project.target_framework}) according to the attached specification document.\n\n"
                    f"## Attached Requirements & Architectural Specification:\n\n{tdd_content}"
                )
            except OSError:
                user_req = f"Software requirements and architectural design for {project.name} ({project.target_framework})."

        if user_req:
            messages.append(
                {
                    "id": f"user-init-{first_run.id}",
                    "sender": "user",
                    "senderName": "You",
                    "timestamp": init_time_str,
                    "text": user_req,
                }
            )

        has_spec = any("SPECIFICATION" in cp.checkpoint_key for cp in checkpoints) or specs_on_disk
        if has_spec:
            messages.append(
                {
                    "id": f"agent1-spec-{latest_run.id}",
                    "sender": "agent1",
                    "senderName": "Agent 1: Documentation Reviewer",
                    "timestamp": time_str,
                    "text": "I have analyzed your software requirements and generated technical specifications.",
                    "checklist": [
                        "Analyzed architecture boundaries & target framework",
                        "Extracted functional requirements & API contracts",
                        "Created test specifications",
                        "Generated Technical Design Document (TDD)",
                    ],
                }
            )

        if has_spec and not approvals:
            engine = ApprovalEngine(db=db)
            app = engine.create_approval_request(
                workflow_run_id=latest_run.id,
                gate_type="SPECIFICATION",
                prompt_text="Please review the technical design and test specifications. Shall I proceed with implementation?",
            )
            db.commit()
            approvals = [app]

        if approvals:
            app = approvals[-1]
            messages.append(
                {
                    "id": f"approval-{app.id}",
                    "sender": "agent1",
                    "senderName": "Agent 1: Documentation Reviewer",
                    "timestamp": time_str,
                    "text": "Human approval required to proceed with code implementation.",
                    "isApprovalCard": True,
                    "approvalRequired": True,
                    "approvalId": str(app.id),
                    "gateType": app.gate_type,
                    "status": app.status,
                    "isApproved": (app.status == "APPROVED"),
                }
            )

    dev_cp = next((cp for cp in reversed(checkpoints) if cp.checkpoint_key == "DEVELOPMENT"), None)
    if dev_cp and not any(m.get("sender") == "agent3" and "checklist" in m for m in messages):
        cp_state: dict[str, Any] = {}
        try:
            cp_state = json.loads(dev_cp.state_data) if dev_cp.state_data else {}
        except (json.JSONDecodeError, TypeError, ValueError):
            cp_state = {}
        if "build_success" in cp_state:
            build_ok = cp_state.get("build_success") is True
            messages.append(
                {
                    "id": f"agent3-{latest_run.id}",
                    "sender": "agent3",
                    "senderName": "Agent 3 (Main Coding Agent)",
                    "timestamp": time_str,
                    "text": (
                        "Channel application build verification recorded as PASSED."
                        if build_ok
                        else "Channel application build verification recorded as FAILED."
                    ),
                    "buildInfo": {
                        "buildSuccess": build_ok,
                    },
                }
            )

    return {
        "run_id": str(latest_run.id) if latest_run else None,
        "run_status": latest_run.status if latest_run else "IDLE",
        "messages": messages,
    }


class RunProjectRequest(BaseModel):
    subsystem: str = "all"


class StopProjectRequest(BaseModel):
    subsystem: str | None = None


def _dir_has_runnable_code(d: Path) -> bool:
    if not d.exists():
        return False
    return (
        any(d.glob("*.csproj"))
        or (d / "main.py").exists()
        or (d / "src" / "main.py").exists()
        or (d / "server.js").exists()
        or (d / "package.json").exists()
    )


@router.post("/{project_id}/run")
def run_project(
    project_id: uuid.UUID,
    req: RunProjectRequest | None = None,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    subsystem = req.subsystem if req else "all"
    mgr = ProjectProcessManager.get_instance()
    try:
        if subsystem not in ("all", "channel-app"):
            return mgr.start_project(project.id, project.target_framework, subsystem=subsystem)

        from src.domain.workspace_utils import resolve_project_workspace

        proj_dir = resolve_project_workspace(
            project.id, project_name=project.name, db=db, base_dir=mgr.base_workspace_dir
        )
        mock_dir = proj_dir / "mock-vendor-api"
        channel_dir = proj_dir / "channel-app"
        has_mock = _dir_has_runnable_code(mock_dir)
        has_channel = _dir_has_runnable_code(channel_dir)

        if not has_mock and not channel_dir.exists():
            raise FileNotFoundError(f"Project directory {channel_dir} does not exist.")

        mock_res = None
        if has_mock:
            mock_res = mgr.start_project(
                project.id, project.target_framework, subsystem="mock-vendor-api"
            )

        if has_channel or not has_mock:
            channel_res = mgr.start_project(
                project.id, project.target_framework, subsystem="channel-app"
            )
            return {
                **channel_res,
                "channel_app": channel_res,
                "mock_vendor_api": mock_res,
            }

        # Only mock-vendor-api exists so far (e.g. during MOCK_DEVELOPMENT approval before Agent 3 runs)
        return {
            **(mock_res or {}),
            "channel_app": None,
            "mock_vendor_api": mock_res,
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to launch project: {e}") from e


@router.post("/{project_id}/stop")
def stop_project(
    project_id: uuid.UUID,
    req: StopProjectRequest | None = None,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    subsystem = req.subsystem if req else None
    mgr = ProjectProcessManager.get_instance()
    res = mgr.stop_project(project.id, subsystem=subsystem)
    return res


@router.get("/{project_id}/status")
def get_project_status(
    project_id: uuid.UUID,
    subsystem: str = "channel-app",
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    mgr = ProjectProcessManager.get_instance()
    if subsystem and subsystem != "all":
        return mgr.get_status(project.id, subsystem)

    channel_status = mgr.get_status(project.id, "channel-app")
    mock_status = mgr.get_status(project.id, "mock-vendor-api")
    frontend_status = mgr.get_status(project.id, "frontend")
    any_running = any(
        s.get("status") in ("RUNNING", "ALREADY_RUNNING")
        for s in (channel_status, mock_status, frontend_status)
    )
    return {
        "status": "RUNNING" if any_running else "STOPPED",
        "channel_app": channel_status,
        "mock_vendor_api": mock_status,
        "frontend": frontend_status,
    }


@router.get("/{project_id}/logs")
def get_project_logs(
    project_id: uuid.UUID,
    subsystem: str = "channel-app",
    tail: int = 100,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(ProjectORM).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    mgr = ProjectProcessManager.get_instance()
    logs = mgr.get_logs(project.id, subsystem=subsystem, tail=tail)
    return {
        "project_id": str(project.id),
        "subsystem": subsystem,
        "logs": logs,
    }
