import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any


def _get_git_binary() -> str:
    found = shutil.which("git")
    if found:
        return found
    localappdata = os.environ.get("LOCALAPPDATA", "")
    if localappdata:
        candidates = list(Path(localappdata).glob("Microsoft/WinGet/Packages/Git.MinGit_*/cmd/git.exe"))
        if candidates and candidates[0].exists():
            return str(candidates[0])
    return "git"

from sqlalchemy.orm import Session

from src.domain.enums import RepositoryType
from src.infrastructure.db.models import GitReleaseManifestORM, GitRepositoryORM, ProjectORM
from src.ports.git_service import IGitService


class GitOperationError(RuntimeError):
    """Raised when a local or remote Git operation fails or violates safety invariants."""


GITIGNORE_TEMPLATES: dict[str, str] = {
    "python": (
        "__pycache__/\n*.py[cod]\n*$py.class\n.env\n.venv/\nenv/\n*.log\n*.db\n*.sqlite\n*.sqlite3\n.pytest_cache/\n"
    ),
    "csharp": (
        "[Bb]in/\n[Oo]bj/\n*.user\n*.suo\n.vs/\n*.log\n*.db\n*.db-shm\n*.db-wal\n*.sqlite\n*.sqlite3\n*.dll\n*.exe\n*.pdb\n*.cache\n*.cache.json\n.env\n"
    ),
    "typescript": (
        "node_modules/\ndist/\n.next/\nnpm-debug.log*\nyarn-debug.log*\nyarn-error.log*\n.env\n*.log\n"
    ),
    "generic": (".env\n*.log\n.DS_Store\nThumbs.db\n*.db\n"),
}


class GitService(IGitService):
    def __init__(self, db: Session, base_workspace_dir: str = "./workspace") -> None:

        self.db = db

        self.base_workspace_dir = Path(base_workspace_dir).resolve()

    def _run_git(self, repo_path: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        from src.application.guardrails.tool_gate import ToolGatePolicy

        cmd = [
            _get_git_binary(),
            "-c",
            "commit.gpgsign=false",
            "-c",
            "safe.directory=*",
            "-c",
            "core.longpaths=true",
        ] + args
        env = ToolGatePolicy.scrub_subprocess_env(
            os.environ,
            extra_env={
                "GIT_AUTHOR_NAME": "AAISE Orchestrator",
                "GIT_AUTHOR_EMAIL": "aaise@local.internal",
                "GIT_COMMITTER_NAME": "AAISE Orchestrator",
                "GIT_COMMITTER_EMAIL": "aaise@local.internal",
                "GIT_TERMINAL_PROMPT": "0",
            },
        )
        try:
            return subprocess.run(
                cmd,
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                check=True,
                timeout=45,
                shell=False,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise GitOperationError(f"git {' '.join(args)} failed (exit {exc.returncode}): {detail}") from exc
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise GitOperationError(f"git {' '.join(args)} failed: {exc}") from exc

    def is_git_enabled(self, project_id: uuid.UUID) -> bool:
        if self.db:
            proj = self.db.query(ProjectORM).filter_by(id=project_id).first()
            if proj and proj.git_remote_url:
                return bool(proj.git_remote_url.strip())
        return False

    def get_repository_path(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
    ) -> str:
        type_str = (
            repo_type.value if isinstance(repo_type, RepositoryType) else str(repo_type)
        ).lower()

        if self.db:
            repo_orm = (
                self.db.query(GitRepositoryORM)
                .filter(
                    GitRepositoryORM.project_id == project_id,
                    GitRepositoryORM.repo_type.ilike(f"%{'channel' if 'channel' in type_str else 'mock'}%"),
                )
                .first()
            )
            if repo_orm and repo_orm.local_path:
                return repo_orm.local_path

        repo_dir_name = "channel-app" if "channel" in type_str else "mock-vendor-api"
        from src.domain.workspace_utils import resolve_project_workspace

        proj_ws = resolve_project_workspace(
            project_id=project_id, db=self.db, base_dir=self.base_workspace_dir
        )
        return str(proj_ws / repo_dir_name)


    def initialize_repository(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        target_framework: str = "generic",
    ) -> str:

        type_str = (
            repo_type.value if isinstance(repo_type, RepositoryType) else str(repo_type).upper()
        )

        from src.domain.workspace_utils import ensure_project_workspace

        ensure_project_workspace(
            project_id=project_id, db=self.db, base_dir=self.base_workspace_dir
        )
        repo_path_str = self.get_repository_path(project_id, repo_type)

        repo_path = Path(repo_path_str)

        # Create directory safely

        repo_path.mkdir(parents=True, exist_ok=True)

        # Initialize git repo if not already initialized

        framework_key = target_framework.lower()
        if any(k in framework_key for k in ("py", "python", "fastapi", "django", "flask")):
            tpl = GITIGNORE_TEMPLATES["python"]
        elif any(k in framework_key for k in ("cs", "csharp", "net", "dotnet")):
            tpl = GITIGNORE_TEMPLATES["csharp"]
        elif any(k in framework_key for k in ("type", "script", "js", "react", "next", "node")):
            tpl = GITIGNORE_TEMPLATES["typescript"]
        else:
            tpl = GITIGNORE_TEMPLATES["generic"]

        gitignore_path = repo_path / ".gitignore"
        if not gitignore_path.exists():
            gitignore_path.write_text(tpl, encoding="utf-8")

        readme_path = repo_path / "README.md"
        if not readme_path.exists():
            readme_path.write_text(
                f"# Project Repository\n\nType: {type_str}\nProject ID: {project_id}\n",
                encoding="utf-8",
            )

        # Always initialize local Git repository independent of remote URL configuration
        if not (repo_path / ".git").exists():
            self._run_git(repo_path, ["init", "-b", "main"])
            self._run_git(repo_path, ["add", "."])
            self._run_git(repo_path, ["commit", "-m", "chore: initial repository structure"])
            self._run_git(repo_path, ["checkout", "-b", "develop"])
            if self.db:
                proj = self.db.query(ProjectORM).filter_by(id=project_id).first()
                if proj and proj.git_remote_url and proj.git_remote_url.strip():
                    from src.application.guardrails.high_risk_guard import HighRiskGuard

                    clean_remote = proj.git_remote_url.strip()
                    allowed, reason = HighRiskGuard.validate_git_remote_url(clean_remote)
                    if not allowed:
                        raise GitOperationError(reason or f"Invalid remote URL: {clean_remote}")
                    self._run_git(repo_path, ["remote", "add", "origin", clean_remote])

        # Persist record in database if not already tracked

        existing = (
            self.db.query(GitRepositoryORM)
            .filter_by(project_id=project_id, repo_type=type_str)
            .first()
        )

        if not existing:
            repo_record = GitRepositoryORM(
                project_id=project_id,
                repo_type=type_str,
                local_path=str(repo_path),
            )

            self.db.add(repo_record)

            self.db.flush()

        return str(repo_path)

    init_repository = initialize_repository

    def create_branch(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        branch_name: str,
        base_branch: str = "develop",
    ) -> str:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot create branch '{branch_name}': '{repo_path}' is not an initialized Git repository.")

        status_res = self._run_git(repo_path, ["status", "--porcelain"])
        if status_res.stdout.strip():
            self._run_git(repo_path, ["add", "-A"])
            self._run_git(repo_path, ["commit", "-m", "chore: auto-save before branching"])

        self._run_git(repo_path, ["checkout", "-B", branch_name])
        return branch_name

    def checkout_branch(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        branch_name: str,
    ) -> None:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot checkout branch '{branch_name}': '{repo_path}' is not an initialized Git repository.")

        status_res = self._run_git(repo_path, ["status", "--porcelain"])
        if status_res.stdout.strip():
            self._run_git(repo_path, ["add", "-A"])
            self._run_git(repo_path, ["commit", "-m", "chore: auto-save before checkout"])

        self._run_git(repo_path, ["checkout", branch_name])

    def merge_branch(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        source_branch: str,
        target_branch: str = "develop",
    ) -> None:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot merge '{source_branch}' into '{target_branch}': '{repo_path}' is not an initialized Git repository.")

        status_res = self._run_git(repo_path, ["status", "--porcelain"])
        if status_res.stdout.strip():
            self._run_git(repo_path, ["add", "-A"])
            self._run_git(repo_path, ["commit", "-m", f"chore: auto-commit before merging {source_branch}"])

        self.checkout_branch(project_id, repo_type, target_branch)
        self._run_git(
            repo_path,
            ["merge", "--no-ff", "-m", f"chore: merge {source_branch} into {target_branch}", source_branch],
        )

    def create_worktree(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        branch_name: str,
        worktree_name: str | None = None,
    ) -> str:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot create worktree: '{repo_path}' is not an initialized Git repository.")
        safe_name = (worktree_name or branch_name).replace("/", "_").replace("\\", "_")
        wt_root = repo_path.parent / ".worktrees"
        wt_root.mkdir(parents=True, exist_ok=True)
        wt_path = (wt_root / safe_name).resolve()
        if wt_path.exists():
            raise GitOperationError(f"Worktree path already exists: {wt_path}")
        self._run_git(repo_path, ["worktree", "add", "-b", branch_name, str(wt_path)])
        return str(wt_path)

    def remove_worktree(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        worktree_path: str | Path,
        force: bool = True,
    ) -> None:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot remove worktree: '{repo_path}' is not an initialized Git repository.")
        args = ["worktree", "remove"]
        if force:
            args.append("--force")
        args.append(str(worktree_path))
        self._run_git(repo_path, args)
        self._run_git(repo_path, ["worktree", "prune"])

    def list_worktrees(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
    ) -> list[str]:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            return []
        res = self._run_git(repo_path, ["worktree", "list", "--porcelain"])
        paths: list[str] = []
        for line in res.stdout.splitlines():
            if line.startswith("worktree "):
                paths.append(line.split("worktree ", 1)[1].strip())
        return paths

    def commit_changes(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        message: str,
    ) -> str:
        valid_prefixes = ("feat:", "fix:", "chore:", "docs:", "test:", "sec:", "refactor:")
        if not any(message.strip().startswith(p) for p in valid_prefixes):
            raise ValueError(
                f"Commit message must follow Conventional Commits ({', '.join(valid_prefixes)}). Given: {message}"
            )

        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot commit changes: '{repo_path}' is not an initialized Git repository.")

        self._run_git(repo_path, ["add", "."])
        status_res = self._run_git(repo_path, ["status", "--porcelain"])
        if status_res.stdout.strip():
            self._run_git(repo_path, ["commit", "-m", message])

        return self.get_current_commit_hash(project_id, repo_type)

    def get_current_commit_hash(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
    ) -> str:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            raise GitOperationError(f"Cannot read commit hash: '{repo_path}' is not an initialized Git repository.")
        res = self._run_git(repo_path, ["rev-parse", "HEAD"])
        return str(res.stdout.strip())

    def create_release_manifest(
        self,
        project_id: uuid.UUID,
        release_tag: str,
        test_run_id: uuid.UUID | None = None,
        security_scan_id: uuid.UUID | None = None,
        workflow_run_id: uuid.UUID | None = None,
        build_status: str = "NOT_RUN",
        build_evidence: str | None = None,
        qa_status: str = "NOT_RUN",
        qa_bypass_reason: str | None = None,
        security_status: str = "NOT_RUN",
        security_bypass_reason: str | None = None,
        approved_by: str | None = None,
        qa_enabled: bool = True,
        security_enabled: bool = True,
        strict_evidence: bool = True,
    ) -> GitReleaseManifestORM:
        channel_hash = self.get_current_commit_hash(project_id, RepositoryType.CHANNEL_APP)
        if len(channel_hash) != 40 or not all(c in "0123456789abcdef" for c in channel_hash.lower()):
            raise GitOperationError(
                f"Invalid channel commit hash '{channel_hash}'; a genuine 40-character Git SHA is required."
            )

        if strict_evidence:
            from src.infrastructure.db.models import SecurityScanORM, TestRunORM

            if build_status != "PASSED" or not (build_evidence and build_evidence.strip()):
                raise ValueError("Release manifest requires genuine PASSED build_status and non-empty build_evidence.")
            if not (approved_by and approved_by.strip()):
                raise ValueError("Release manifest requires human approver identity (approved_by).")
            if qa_enabled:
                if test_run_id is None:
                    raise ValueError("Release manifest requires test_run_id when QA is enabled.")
                test_run = self.db.query(TestRunORM).filter_by(id=test_run_id, project_id=project_id).first()
                if not test_run:
                    raise ValueError(f"QA test_run_id '{test_run_id}' does not exist for project '{project_id}'.")
                if workflow_run_id is not None and test_run.workflow_run_id != workflow_run_id:
                    raise ValueError(
                        f"QA test_run_id '{test_run_id}' belongs to workflow '{test_run.workflow_run_id}', not current workflow '{workflow_run_id}'."
                    )
                if test_run.status != "PASSED" or test_run.failed_count > 0 or test_run.passed_count <= 0:
                    raise ValueError(
                        f"QA test run '{test_run_id}' is not PASSED (status={test_run.status}, passed={test_run.passed_count}, failed={test_run.failed_count})."
                    )
            else:
                if not qa_status.upper().startswith("SKIPPED") or not (qa_bypass_reason and qa_bypass_reason.strip()):
                    raise ValueError("Disabled QA requires qa_status='SKIPPED...' and non-empty qa_bypass_reason.")
            if security_enabled:
                if security_scan_id is None:
                    raise ValueError("Release manifest requires security_scan_id when Security Reviewer is enabled.")
                sec_scan = self.db.query(SecurityScanORM).filter_by(id=security_scan_id, project_id=project_id).first()
                if not sec_scan:
                    raise ValueError(f"Security scan '{security_scan_id}' does not exist for project '{project_id}'.")
                if workflow_run_id is not None and sec_scan.workflow_run_id != workflow_run_id:
                    raise ValueError(
                        f"Security scan '{security_scan_id}' belongs to workflow '{sec_scan.workflow_run_id}', not current workflow '{workflow_run_id}'."
                    )
                if sec_scan.status != "PASSED":
                    raise ValueError(
                        f"Security scan '{security_scan_id}' is not PASSED (status={sec_scan.status})."
                    )
            else:
                if not security_status.upper().startswith(("SKIPPED", "NOT_SCANNED")) or not (
                    security_bypass_reason and security_bypass_reason.strip()
                ):
                    raise ValueError(
                        "Disabled Security requires security_status='SKIPPED...' or 'NOT_SCANNED' "
                        "and non-empty security_bypass_reason."
                    )

        mock_hash = None
        mock_path = Path(self.get_repository_path(project_id, RepositoryType.MOCK_VENDOR_API))
        if (mock_path / ".git").exists():
            mock_hash = self.get_current_commit_hash(project_id, RepositoryType.MOCK_VENDOR_API)

        manifest = GitReleaseManifestORM(
            project_id=project_id,
            release_tag=release_tag,
            channel_commit_hash=channel_hash,
            mock_commit_hash=mock_hash,
            test_run_id=test_run_id,
            security_scan_id=security_scan_id,
            build_status=build_status,
            build_evidence=build_evidence,
            qa_status=qa_status,
            qa_bypass_reason=qa_bypass_reason,
            security_status=security_status,
            security_bypass_reason=security_bypass_reason,
            approved_by=approved_by,
        )

        self.db.add(manifest)
        self.db.flush()
        return manifest

    def set_remote(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        remote_url: str,
        remote_name: str = "origin",
    ) -> str:
        from src.application.guardrails.high_risk_guard import HighRiskGuard

        clean_url = remote_url.strip()
        allowed, reason = HighRiskGuard.validate_git_remote_url(clean_url)
        if not allowed:
            raise GitOperationError(reason or f"Invalid remote URL: {clean_url}")

        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            self._run_git(repo_path, ["init"])
        remotes_res = self._run_git(repo_path, ["remote"])
        existing_remotes = [r.strip() for r in remotes_res.stdout.splitlines() if r.strip()]
        if remote_name in existing_remotes:
            self._run_git(repo_path, ["remote", "set-url", remote_name, clean_url])
        else:
            self._run_git(repo_path, ["remote", "add", remote_name, clean_url])
        return clean_url

    def push(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        remote_name: str = "origin",
        branch_name: str = "develop",
    ) -> tuple[bool, str]:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        try:
            res = self._run_git(repo_path, ["push", "-u", remote_name, branch_name])
            return True, res.stdout
        except subprocess.CalledProcessError as e:
            return False, e.stderr or e.stdout or str(e)
        except (OSError, GitOperationError) as e:
            return False, str(e)

    def push_to_remote(
        self,
        project_id: uuid.UUID,
        repo_type: RepositoryType | str,
        remote_url: str,
        branch_name: str | None = None,
    ) -> dict[str, Any]:

        repo_path = Path(self.get_repository_path(project_id, repo_type))

        if not repo_path.exists():
            return {
                "success": False,
                "remote_url": remote_url,
                "branch": branch_name or "develop",
                "error": f"Repository directory not found at {repo_path}.",
            }

        # Auto-initialize local Git repository if in File Mode
        if not (repo_path / ".git").exists():
            try:
                self._run_git(repo_path, ["init", "-b", "main"])
                self._run_git(repo_path, ["add", "-A"])
                self._run_git(repo_path, ["commit", "-m", "feat: initial release implementation"])
                self._run_git(repo_path, ["checkout", "-b", "develop"])
            except (OSError, GitOperationError, subprocess.SubprocessError) as e:
                return {
                    "success": False,
                    "remote_url": remote_url,
                    "branch": branch_name or "develop",
                    "error": f"Failed to initialize local Git repository: {e}",
                }
        else:
            # Commit any uncommitted changes before pushing
            status_res = self._run_git(repo_path, ["status", "--porcelain"])
            if status_res.stdout.strip():
                self._run_git(repo_path, ["add", "-A"])
                self._run_git(repo_path, ["commit", "-m", "feat: update release artifacts"])

        # Ensure clean remote URL format and enforce SSRF/scheme validation
        from src.application.guardrails.high_risk_guard import HighRiskGuard

        remote_url = remote_url.strip()
        allowed, reason = HighRiskGuard.validate_git_remote_url(remote_url)
        if not allowed:
            return {
                "success": False,
                "remote_url": remote_url,
                "branch": branch_name or "develop",
                "error": reason or f"Invalid remote URL: {remote_url}",
            }

        # Check existing remotes
        remotes_res = self._run_git(repo_path, ["remote"])
        existing_remotes = [r.strip() for r in remotes_res.stdout.splitlines() if r.strip()]

        if "origin" in existing_remotes:
            self._run_git(repo_path, ["remote", "set-url", "origin", remote_url])
        else:
            self._run_git(repo_path, ["remote", "add", "origin", remote_url])

        if self.db:
            proj = self.db.query(ProjectORM).filter_by(id=project_id).first()
            if proj and getattr(proj, "git_remote_url", None) != remote_url:
                proj.git_remote_url = remote_url
                self.db.commit()

        # Get current branch if not specified
        if not branch_name:
            branch_res = self._run_git(repo_path, ["branch", "--show-current"])
            branch_name = branch_res.stdout.strip() or "develop"

        try:
            push_res = self._run_git(repo_path, ["push", "-u", "origin", branch_name])
            output = push_res.stdout or push_res.stderr or "Pushed successfully."

            return {
                "success": True,
                "remote_url": remote_url,
                "branch": branch_name,
                "output": output.strip(),
            }

        except (GitOperationError, subprocess.CalledProcessError) as e:
            err_msg = getattr(e, "stderr", None) or getattr(e, "stdout", None) or str(e)

            return {
                "success": False,
                "remote_url": remote_url,
                "branch": branch_name,
                "error": err_msg.strip(),
            }

    def get_diff(self, project_id: uuid.UUID, repo_type: RepositoryType | str) -> str:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            return ""

        exclude_args = [
            ":(exclude)bin",
            ":(exclude)obj",
            ":(exclude)*.dll",
            ":(exclude)*.exe",
            ":(exclude)*.pdb",
            ":(exclude)*.db",
            ":(exclude)*.sqlite",
            ":(exclude)*.cache*",
            ":(exclude)*.pyc",
            ":(exclude)__pycache__",
        ]

        # Check if HEAD~1 exists before diffing against it
        has_parent = True
        try:
            self._run_git(repo_path, ["rev-parse", "--verify", "HEAD~1"])
        except GitOperationError:
            has_parent = False

        if has_parent:
            res = self._run_git(repo_path, ["diff", "HEAD~1", "HEAD", "--", ".", *exclude_args])
        else:
            res = self._run_git(repo_path, ["diff", "--", ".", *exclude_args])
        if not res.stdout.strip():
            res = self._run_git(repo_path, ["diff", "--", ".", *exclude_args])

        clean_lines = [
            line for line in res.stdout.splitlines()
            if not line.startswith("Binary files ")
        ]
        return "\n".join(clean_lines).strip()

    def get_all_branches(self, project_id: uuid.UUID, repo_type: RepositoryType | str) -> list[str]:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            return []

        res = self._run_git(repo_path, ["branch", "--list"])
        return [
            b.strip().lstrip("* ").strip() for b in res.stdout.splitlines() if b.strip()
        ]

    def get_current_branch(
        self, project_id: uuid.UUID, repo_type: RepositoryType | str
    ) -> str | None:
        repo_path = Path(self.get_repository_path(project_id, repo_type))
        if not (repo_path / ".git").exists():
            return None

        res = self._run_git(repo_path, ["branch", "--show-current"])
        cur = res.stdout.strip()
        return cur if cur else None
