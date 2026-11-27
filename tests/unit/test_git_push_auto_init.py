import uuid
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from src.infrastructure.db.models import ProjectORM
from src.domain.enums import RepositoryType
from src.infrastructure.git.git_service import GitService
from src.api.routes.workflow import handle_git_push_intent


def test_push_to_remote_auto_initializes_file_mode(tmp_path):
    project_id = uuid.uuid4()
    channel_dir = tmp_path / str(project_id) / "channel-app"
    channel_dir.mkdir(parents=True)
    (channel_dir / "Program.cs").write_text("Console.WriteLine(\"Hello\");", encoding="utf-8")
    (channel_dir / "README.md").write_text("# Test App", encoding="utf-8")

    assert not (channel_dir / ".git").exists()

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter_by.return_value.first.return_value = None

    service = GitService(db=mock_db, base_workspace_dir=str(tmp_path))

    orig_run = service._run_git

    def fake_run_git(repo_path, args):
        if args[0] == "push":
            res = MagicMock()
            res.stdout = "branch 'develop' set up to track 'origin/develop'."
            res.stderr = ""
            return res
        return orig_run(repo_path, args)

    with patch.object(service, "_run_git", side_effect=fake_run_git):
        res = service.push_to_remote(
            project_id=project_id,
            repo_type=RepositoryType.CHANNEL_APP,
            remote_url="https://github.com/example/test-repo.git",
        )

        assert res["success"] is True
        assert res["branch"] == "develop"
        assert (channel_dir / ".git").exists()


def test_handle_git_push_intent_detects_existing_code_without_git(tmp_path):
    project_id = uuid.uuid4()
    channel_dir = tmp_path / str(project_id) / "channel-app"
    channel_dir.mkdir(parents=True)
    (channel_dir / "Program.cs").write_text("Console.WriteLine(\"Hello\");", encoding="utf-8")

    mock_project = MagicMock(spec=ProjectORM)
    mock_project.id = project_id
    mock_project.name = "My Test Project"

    mock_db = MagicMock()
    mock_db.query.return_value.filter_by.return_value.first.return_value = mock_project

    with patch("src.api.routes.workflow.GitService") as MockGitService:
        instance = MockGitService.return_value
        instance.get_repository_path.side_effect = lambda pid, rtype: str(
            tmp_path / str(pid) / ("channel-app" if "channel" in str(rtype).lower() else "mock-vendor-api")
        )
        instance.push_to_remote.return_value = {
            "success": True,
            "remote_url": "https://github.com/example/test-repo.git",
            "branch": "develop",
            "output": "Pushed to develop",
        }

        resp = handle_git_push_intent(
            user_text="push https://github.com/example/test-repo.git",
            project_id=str(project_id),
            db=mock_db,
        )

        assert resp is not None
        assert resp.status == "PUSH_SUCCESS"
        assert "Git Push Successful" in resp.assistant_reply
