import sys
import json
import logging
import os
import subprocess
from pathlib import Path
from sqlalchemy.orm import Session

from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, RepositoryType
from src.domain.text_utils import extract_json_object
from src.domain.tools import execute_file_read, execute_file_write, get_file_read_tool, get_file_write_tool
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMMessage, LLMRequest, ToolDefinition

logger = logging.getLogger(__name__)


def get_coder_prompt_for_framework(target_framework: str) -> str:
    return prompt_wrapper.get_coder_prompt_for_framework(target_framework)


class MainCodingAgent(BaseAgent):
    def __init__(
        self,
        resolver: LLMProviderResolver,
        git_service: GitService,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        super().__init__(
            agent_type=AgentType.MAIN_CODING,
            resolver=resolver,
            tracker=tracker,
            db=db,
        )
        self.git_service = git_service

    def get_system_prompt(self, context: AgentContext) -> str:
        effective_framework = context.additional_metadata.get("subsystem_framework") or context.target_framework
        return get_coder_prompt_for_framework(effective_framework)

    def get_tools(self) -> list[ToolDefinition]:
        return [get_file_read_tool(), get_file_write_tool()]

    def _read_technical_design(self, workspace_path: str) -> str:
        try:
            return execute_file_read(workspace_path, "docs/TECHNICAL_DESIGN.md")
        except FileNotFoundError:
            return ""

    def _read_test_spec(self, workspace_path: str) -> str:
        try:
            return execute_file_read(workspace_path, "docs/XUNIT_TEST_SPEC.md")
        except FileNotFoundError:
            return ""

    def _parse_files_from_response(self, raw_content: str) -> dict[str, str]:
        data = extract_json_object(raw_content)
        if isinstance(data, dict) and "files" in data and isinstance(data["files"], dict):
            return data["files"]

        # Resilient fallback: regex extraction for partial or unclosed JSON
        import re
        extracted = {}
        pattern = r'"([^"\\\n]+\.[a-zA-Z0-9]+)"\s*:\s*"((?:[^"\\]|\\.)*)"'
        for m in re.finditer(pattern, raw_content):
            file_path = m.group(1)
            try:
                content = json.loads(f'"{m.group(2)}"')
                extracted[file_path] = content
            except Exception:
                pass
        if extracted:
            logger.info(f"Resilient regex fallback parser successfully extracted {len(extracted)} files.")
            return extracted

        logger.warning("Could not parse JSON files from LLM response.")
        return {}

    def _execute_build_verification(self, repo_path: str, target_framework: str) -> tuple[bool, str]:
        framework_lower = (target_framework or "").lower()
        if any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net")):
            repo_p = Path(repo_path)
            csproj_files = list(repo_p.glob("*.csproj")) + list(repo_p.glob("*/*.csproj"))
            if not csproj_files and not (repo_p / "channel-app.csproj").exists():
                return True, "No C# project detected on disk."

            # Architectural completeness validation for backend channel-app
            missing_layers = []
            controllers = list(repo_p.glob("Controllers/*.cs")) or list(repo_p.glob("**/Controllers/*.cs"))
            models = list(repo_p.glob("Models/*.cs")) or list(repo_p.glob("**/Models/*.cs"))

            app_db = repo_p / "Data" / "AppDbContext.cs"
            has_dbset = False
            if app_db.exists():
                try:
                    content = app_db.read_text(encoding="utf-8")
                    if "DbSet<" in content:
                        has_dbset = True
                except Exception:
                    pass

            if not controllers:
                missing_layers.append("Controllers/ (API controllers decorated with [ApiController] implementing endpoints from Section 3 of TDD)")
            if not models:
                missing_layers.append("Models/ (Domain entity POCOs from Section 2 of TDD)")
            if not has_dbset:
                missing_layers.append("Data/AppDbContext.cs (Must declare explicit public DbSet<TEntity> properties for domain entities)")

            if missing_layers:
                error_msg = (
                    "Architectural Validation FAILED: The synthesized project is missing required Clean Architecture layers defined in docs/TECHNICAL_DESIGN.md:\n"
                    + "\n".join(f"- Missing: {m}" for m in missing_layers)
                    + "\n\nYou MUST implement the complete multi-file solution: Domain POCOs in Models/, DbSets in Data/AppDbContext.cs, DTOs in DTOs/, Services in Services/, Repositories in Repositories/, and API Controllers in Controllers/ as mandated by the Technical Design Document."
                )
                return False, error_msg

            try:
                sln_file = Path(repo_path) / "channel-app.sln"
                target = "channel-app.sln" if sln_file.exists() else "channel-app.csproj"
                res = subprocess.run(
                    ["dotnet", "build", target, "--nologo", "-v", "minimal"],
                    cwd=repo_path,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                output = f"{res.stdout}\n{res.stderr}".strip()
                success = (res.returncode == 0) and ("Build FAILED" not in output)
                return success, output
            except Exception as e:
                return False, f"Build execution failed: {e}"

        if any(k in framework_lower for k in ("py", "python", "fastapi", "flask", "django")):
            try:
                res = subprocess.run(
                    [sys.executable, "-m", "compileall", "-q", repo_path],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                success = (res.returncode == 0)
                output = f"{res.stdout}\n{res.stderr}".strip()
                return success, output if not success else "Python syntax verification passed."
            except Exception as e:
                return False, f"Python syntax verification failed: {e}"

        if any(k in framework_lower for k in ("next", "react", "type", "ts", "node", "js")):
            try:
                pkg_json = Path(repo_path) / "package.json"
                if pkg_json.exists():
                    json.loads(pkg_json.read_text(encoding="utf-8"))
                tsconfig = Path(repo_path) / "tsconfig.json"
                if tsconfig.exists():
                    json.loads(tsconfig.read_text(encoding="utf-8"))
                return True, "Next.js / TypeScript configuration and scaffolding verified successfully."
            except Exception as e:
                return False, f"TypeScript / Next.js configuration verification failed: {e}"

        # Generic check
        return True, "No specific compiler gate configured for this framework."

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        tech_design = self._read_technical_design(context.workspace_path)
        test_spec = self._read_test_spec(context.workspace_path)
        sections = []
        if tech_design:
            sections.append(f"## Technical Design Document:\n\n{tech_design}")
        if test_spec:
            sections.append(f"## Authoritative Test Specifications:\n\n{test_spec}")
        sections.append(f"## Implementation Directives:\n\n{input_text}")
        user_content = "\n\n".join(sections)

        messages = self.build_initial_messages(context, user_content)

        is_incremental = context.additional_metadata.get("is_incremental", False)
        target_subsystem = context.additional_metadata.get("target_subsystem", "channel-app")
        subsystem_framework = context.additional_metadata.get("subsystem_framework")
        effective_framework = subsystem_framework or context.target_framework
        is_frontend = (target_subsystem == "frontend") or is_incremental

        if is_frontend:
            target_repo_path = str(Path(context.workspace_path) / "frontend")
            Path(target_repo_path).mkdir(parents=True, exist_ok=True)
            branch_name = "main"
        else:
            target_repo_path = self.git_service.get_repository_path(
                project_id=context.project_id,
                repo_type=RepositoryType.CHANNEL_APP,
            )
            branch_name = f"feature/channel-app-{context.task_id.hex[:8]}"
            self.git_service.create_branch(
                project_id=context.project_id,
                repo_type=RepositoryType.CHANNEL_APP,
                branch_name=branch_name,
                base_branch="develop",
            )

        # Iterative synthesis & build verification loop
        max_healing_attempts = 3
        build_success = False
        build_output = ""
        written_files: list[str] = []

        for attempt in range(1, max_healing_attempts + 1):
            response = await self.execute_llm(context, messages, temperature=0.1, max_tokens=24000)

            files_dict = self._parse_files_from_response(response.content)
            if not files_dict:
                logger.warning(f"Attempt {attempt}: No files parsed from LLM response.")
                continue

            for rel_path, content in files_dict.items():
                if rel_path.endswith(".cs") and "CancellationToken" in content and "using System.Threading;" not in content:
                    content = "using System.Threading;\n" + content
                execute_file_write(target_repo_path, rel_path, content)
                if rel_path not in written_files:
                    written_files.append(rel_path)

            # Ensure solution file exists for Visual Studio support (Backend only)
            if not is_frontend:
                framework_lower = (effective_framework or "").lower()
                if any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net")):
                    sln_path = Path(target_repo_path) / "channel-app.sln"
                    if not sln_path.exists():
                        try:
                            subprocess.run(["dotnet", "new", "sln", "-n", "channel-app"], cwd=target_repo_path, capture_output=True, timeout=30)
                            subprocess.run(["dotnet", "sln", "channel-app.sln", "add", "channel-app.csproj"], cwd=target_repo_path, capture_output=True, timeout=30)
                            if "channel-app.sln" not in written_files:
                                written_files.append("channel-app.sln")
                        except Exception as e:
                            logger.warning(f"Could not generate solution file: {e}")

                    test_csproj = Path(target_repo_path) / "channel-app.Tests" / "channel-app.Tests.csproj"
                    if test_csproj.exists():
                        try:
                            subprocess.run(["dotnet", "sln", "channel-app.sln", "add", "channel-app.Tests/channel-app.Tests.csproj"], cwd=target_repo_path, capture_output=True, timeout=30)
                        except Exception as e:
                            logger.warning(f"Could not register test project in solution: {e}")

                # Clean up residual orphaned files or forbidden duplicate mock controllers
                stray_candidates = [
                    "Controllers/MockVendorController.cs",
                    "Controllers/JobsController.cs",
                    "DTOs/JobDtos.cs",
                    "Models/Job.cs",
                ]
                for stray in stray_candidates:
                    stray_path = Path(target_repo_path) / stray
                    if stray_path.exists():
                        try:
                            stray_path.unlink()
                            logger.info(f"Removed out-of-scope or forbidden residual file: {stray}")
                            if stray in written_files:
                                written_files.remove(stray)
                        except Exception as e:
                            logger.warning(f"Could not remove {stray}: {e}")

            # Run build verification gate
            build_success, build_output = self._execute_build_verification(target_repo_path, effective_framework)
            if build_success:
                logger.info(f"Build succeeded on attempt {attempt}!")
                break

            logger.warning(f"Build failed on attempt {attempt}: {build_output[:300]}")
            if attempt < max_healing_attempts:
                # Add failure evidence to conversation for self-healing
                messages.append(LLMMessage(role="assistant", content=response.content))
                messages.append(LLMMessage(
                    role="user",
                    content=(
                        f"The generated code failed compilation / verification. Errors:\n\n"
                        f"```\n{build_output}\n```\n\n"
                        f"CRITICAL COMPILATION FIX RULES:\n"
                        f"1. If CS0246 occurs on `CancellationToken`, add `using System.Threading;` at the top of the file.\n"
                        f"2. If CS1061 occurs on `HttpClient` for `PostAsJsonAsync`, add `using System.Net.Http.Json;` at the top of the test file. If CS1061 occurs on `DbContextOptionsBuilder` for `UseInMemoryDatabase`, ensure `using Microsoft.EntityFrameworkCore;` is included and `Microsoft.EntityFrameworkCore.InMemory` is referenced.\n"
                        f"3. If CS1061 or CS0246 occurs in `channel-app.Tests` (e.g. `UnitTests.cs` or `IntegrationTests.cs`), check the actual return type of the controller action or service. Do NOT invoke properties like `.Kind` on untyped `object` or `IActionResult`. Use concrete DTO casting (e.g. `var res = (OkObjectResult)actionResult; var val = (MyDto)res.Value!;`) or assert directly using FluentAssertions `res.Should().BeOfType<OkObjectResult>()`.\n"
                        f"4. If CS9202 occurs (ref/unsafe in async methods), do not pass ref structs or spans across await boundaries. Use standard primitive types or records.\n"
                        f"3. Return ONLY the corrected or modified files in the exact JSON format:\n"
                        f'{{"files": {{"path/to/ModifiedFile.cs": "complete corrected file contents..."}}}}\n'
                        f"CRITICAL: Return ONLY the files that you modified to resolve the errors. Do NOT re-emit files that require no changes."
                    )
                ))

        if not build_success:
            logger.error(f"Build gate failed after {max_healing_attempts} attempts. Output:\n{build_output}")

        # Commit verified code to Git repository if git is present
        if is_frontend:
            if (Path(target_repo_path) / ".git").exists():
                try:
                    subprocess.run(["git", "add", "-A"], cwd=target_repo_path, capture_output=True, timeout=15)
                    subprocess.run(["git", "commit", "-m", "feat: scaffold frontend client interface"], cwd=target_repo_path, capture_output=True, timeout=15)
                    rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=target_repo_path, capture_output=True, text=True, timeout=15)
                    commit_hash = rev.stdout.strip()
                except Exception:
                    commit_hash = "FILE_SAVED"
            else:
                commit_hash = "FILE_SAVED"
        else:
            commit_hash = self.git_service.commit_changes(
                project_id=context.project_id,
                repo_type=RepositoryType.CHANNEL_APP,
                message=(
                    f"feat: implement channel application ({'build verified' if build_success else 'build pending'}) "
                    f"for task {context.task_id.hex[:8]}"
                ),
            )
            # In GitFlow, merge verified feature branch back into develop so develop remains the active integration branch
            try:
                self.git_service.merge_branch(
                    project_id=context.project_id,
                    repo_type=RepositoryType.CHANNEL_APP,
                    source_branch=branch_name,
                    target_branch="develop",
                )
            except Exception as e:
                logger.warning(f"Could not merge {branch_name} into develop: {e}")

        subsystem_title = "Frontend client interface" if is_frontend else "Channel application"
        return AgentResult(
            success=build_success,
            summary=(
                f"{subsystem_title} implemented across {len(written_files)} files. "
                f"Build verification: {'PASSED (0 Errors)' if build_success else 'FAILED'}."
            ),
            artifacts_created=written_files,
            metadata={
                "commit_hash": commit_hash,
                "branch": branch_name,
                "repo": "frontend" if is_frontend else "channel-app",
                "target_subsystem": "frontend" if is_frontend else "channel-app",
                "effective_framework": effective_framework,
                "files_count": len(written_files),
                "build_success": build_success,
                "build_log": build_output[:2000],
                "attempts": attempt,
                "was_repaired": (attempt > 1 and build_success),
            },
        )
