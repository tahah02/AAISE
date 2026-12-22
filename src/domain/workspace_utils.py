import re
import uuid
from pathlib import Path
from typing import Any

MARKER_FILENAME = ".aaise_project_id"


def slugify_project_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (name or "").strip()).strip("_")
    return cleaned[:64] if cleaned else "Project"


def resolve_project_workspace(
    project_id: uuid.UUID | str,
    project_name: str | None = None,
    db: Any | None = None,
    base_dir: str | Path = "./workspace",
) -> Path:
    base = Path(base_dir).resolve()
    pid_str = str(project_id)

    # 1. Backward compatibility for existing UUID-named workspaces
    legacy_dir = base / pid_str
    if legacy_dir.exists():
        return legacy_dir

    # 2. Check marker files in existing named workspaces (works even without DB session)
    if base.exists():
        for child in base.iterdir():
            if not child.is_dir():
                continue
            marker = child / MARKER_FILENAME
            if marker.exists():
                try:
                    if marker.read_text(encoding="utf-8").strip() == pid_str:
                        return child
                except OSError:
                    continue

    # 3. Look up persisted repo path or project name from DB if available
    if db is not None:
        try:
            from src.infrastructure.db.models import GitRepositoryORM, ProjectORM

            pid_uuid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(pid_str)
            proj = db.query(ProjectORM).filter_by(id=pid_uuid).first()
            if proj and getattr(proj, "custom_workspace_path", None):
                custom_dir = Path(proj.custom_workspace_path).resolve()
                return custom_dir
            repo_rec = db.query(GitRepositoryORM).filter_by(project_id=pid_uuid).first()
            if repo_rec and repo_rec.local_path:
                parent_dir = Path(repo_rec.local_path).resolve().parent
                if parent_dir.exists():
                    return parent_dir
            if not project_name and proj and proj.name:
                project_name = proj.name
        except Exception:  # noqa: BLE001 - DB lookup fallback to filesystem naming
            project_name = project_name or None

    if not project_name or not project_name.strip():
        return legacy_dir

    slug = slugify_project_name(project_name)
    preferred = base / slug
    if preferred.exists():
        marker = preferred / MARKER_FILENAME
        if marker.exists():
            try:
                if marker.read_text(encoding="utf-8").strip() == pid_str:
                    return preferred
                return base / f"{slug}_{pid_str[:6]}"
            except OSError:
                return base / f"{slug}_{pid_str[:6]}"
        return base / f"{slug}_{pid_str[:6]}"

    return preferred


def ensure_project_workspace(
    project_id: uuid.UUID | str,
    project_name: str | None = None,
    db: Any | None = None,
    base_dir: str | Path = "./workspace",
) -> Path:
    ws_dir = resolve_project_workspace(
        project_id=project_id,
        project_name=project_name,
        db=db,
        base_dir=base_dir,
    )
    ws_dir.mkdir(parents=True, exist_ok=True)
    marker = ws_dir / MARKER_FILENAME
    if not marker.exists():
        try:
            marker.write_text(str(project_id), encoding="utf-8")
        except OSError:
            return ws_dir
    return ws_dir
