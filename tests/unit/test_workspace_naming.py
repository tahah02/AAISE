import uuid
from pathlib import Path

from src.domain.workspace_utils import (
    ensure_project_workspace,
    resolve_project_workspace,
    slugify_project_name,
)


def test_slugify_project_name():
    assert slugify_project_name("Project 21") == "Project_21"
    assert slugify_project_name("Wedding & Banquet Hall (HMS)") == "Wedding_Banquet_Hall_HMS"
    assert slugify_project_name("   ") == "Project"


def test_new_project_uses_readable_folder_name(tmp_path: Path):
    pid = uuid.uuid4()
    ws = ensure_project_workspace(pid, project_name="Project 21", base_dir=tmp_path)
    assert ws.name == "Project_21"
    assert ws.exists()
    # Subsequent lookup without project_name still resolves via marker file
    assert resolve_project_workspace(pid, base_dir=tmp_path) == ws


def test_legacy_uuid_folder_remains_backward_compatible(tmp_path: Path):
    pid = uuid.uuid4()
    legacy = tmp_path / str(pid)
    legacy.mkdir()
    assert resolve_project_workspace(pid, project_name="Project 18", base_dir=tmp_path) == legacy


def test_duplicate_project_names_avoid_collision(tmp_path: Path):
    p1 = uuid.uuid4()
    p2 = uuid.uuid4()
    ws1 = ensure_project_workspace(p1, project_name="Student API", base_dir=tmp_path)
    ws2 = ensure_project_workspace(p2, project_name="Student API", base_dir=tmp_path)
    assert ws1.name == "Student_API"
    assert ws2.name == f"Student_API_{str(p2)[:6]}"
    assert ws1 != ws2
    assert resolve_project_workspace(p1, base_dir=tmp_path) == ws1
    assert resolve_project_workspace(p2, base_dir=tmp_path) == ws2
