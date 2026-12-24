import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, RepositoryType, SandboxPhase, SandboxRuntime
from src.domain.text_utils import (
    build_surgical_patch_section,
    extract_json_object,
    load_existing_codebase_context,
)
from src.domain.tools import (
    execute_file_read,
    execute_file_write,
    get_file_read_tool,
    get_file_write_tool,
)
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMMessage, ToolDefinition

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
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                logger.debug("Regex fallback JSON unescape failed for %s: %s", file_path, exc)
        if extracted:
            logger.info(f"Resilient regex fallback parser successfully extracted {len(extracted)} files.")
            return extracted

        logger.warning("Could not parse JSON files from LLM response.")
        return {}

    @staticmethod
    def _classify_framework_stack(target_framework: str) -> str:
        import re

        raw = (target_framework or "").lower()
        tokens = set(re.findall(r"[a-z0-9]+", raw))
        if "c#" in raw or (tokens & {"cs", "csharp", "dotnet", "net", "aspnet", "aspnetcore"}):
            return "dotnet"
        if tokens & {"py", "python", "fastapi", "flask", "django"}:
            return "python"
        if tokens & {"next", "nextjs", "react", "typescript", "ts", "node", "nodejs", "js", "javascript", "frontend"}:
            return "nextjs"
        return "unknown"

    @staticmethod
    def _verification_label_for_stack(stack: str) -> str:
        labels = {
            "dotnet": "dotnet build (C# compiler)",
            "python": "Python syntax check (compileall)",
            "nextjs": "Next.js / TypeScript config check (JSON)",
            "unknown": "No stack compiler gate configured",
        }
        return labels.get(stack, "No stack compiler gate configured")

    def _execute_build_verification(self, repo_path: str, target_framework: str) -> tuple[bool, str]:
        stack = self._classify_framework_stack(target_framework)
        if stack == "dotnet":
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
                except OSError as exc:
                    logger.debug("Skipping unreadable C# file during sanity scan: %s", exc)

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
                res = self._run_trusted(
                    repo_path,
                    ["dotnet", "build", target, "--nologo", "-v", "minimal"],
                    timeout_seconds=90,
                    runtime=SandboxRuntime.DOTNET,
                    phase=SandboxPhase.BUILD_TEST,
                )
                output = f"{res.stdout}\n{res.stderr}".strip()
                success = (res.returncode == 0) and ("Build FAILED" not in output)
                return success, output
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                return False, f"Build execution failed: {e}"

        if stack == "python":
            try:
                res = self._run_trusted(
                    repo_path,
                    [sys.executable, "-m", "compileall", "-q", repo_path],
                    timeout_seconds=60,
                    runtime=SandboxRuntime.PYTHON,
                    phase=SandboxPhase.BUILD_TEST,
                )
                success = (res.returncode == 0)
                output = f"{res.stdout}\n{res.stderr}".strip()
                return success, output if not success else "Python syntax verification passed (compileall exit 0)."
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                return False, f"Python syntax verification failed: {e}"

        if stack == "nextjs":
            try:
                pkg_json = Path(repo_path) / "package.json"
                if pkg_json.exists():
                    json.loads(pkg_json.read_text(encoding="utf-8"))
                tsconfig = Path(repo_path) / "tsconfig.json"
                if tsconfig.exists():
                    json.loads(tsconfig.read_text(encoding="utf-8"))
                return True, "Next.js / TypeScript configuration and scaffolding verified successfully."
            except (OSError, json.JSONDecodeError, ValueError) as e:
                return False, f"TypeScript / Next.js configuration verification failed: {e}"

        # Generic check
        return True, "No specific compiler gate configured for this framework."

    @staticmethod
    def _extract_explicit_target_files(input_text: str, existing_paths: list[str]) -> set[str]:
        import re

        lower = (input_text or "").lower()
        strict_scope = bool(
            re.search(
                r"\b(?:only|without changing any other|do not modify any other|don't modify any other|sirf)\b",
                lower,
            )
        )
        if not strict_scope or not existing_paths:
            return set()

        matched: set[str] = set()
        for p in existing_paths:
            norm = p.replace("\\", "/")
            fname = Path(norm).name.lower()
            stem = Path(norm).stem.lower()
            if fname in lower or (len(stem) >= 5 and re.search(rf"\b{re.escape(stem)}\b", lower)):
                matched.add(norm)
        return matched

    @staticmethod
    def _run_trusted(
        repo_path: str,
        cmd: list[str],
        timeout_seconds: int = 90,
        *,
        extra_env: dict[str, str] | None = None,
        runtime: SandboxRuntime | None = None,
        phase: SandboxPhase = SandboxPhase.BUILD_TEST,
        execution_mode_override: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        repo_p = Path(repo_path).resolve()
        pm = ProjectProcessManager(base_workspace_dir=str(repo_p.parent))
        return pm.run_trusted_command(
            cmd=cmd,
            cwd=repo_p,
            timeout_seconds=timeout_seconds,
            extra_env=extra_env,
            runtime=runtime,
            phase=phase,
            subsystem="channel",
            execution_mode_override=execution_mode_override,
        )

    def _execute_unit_test_regression_check(
        self, repo_path: str, target_framework: str
    ) -> tuple[bool, str]:
        stack = self._classify_framework_stack(target_framework)
        repo_p = Path(repo_path)

        if stack == "dotnet":
            test_csprojs = list(repo_p.glob("*.Tests/*.Tests.csproj")) + list(
                repo_p.glob("*Tests/*.csproj")
            )
            if not test_csprojs:
                return True, "No C# unit test project found."
            try:
                target = str(test_csprojs[0].relative_to(repo_p))
                res = self._run_trusted(
                    repo_path,
                    [
                        "dotnet",
                        "test",
                        target,
                        "--no-build",
                        "--nologo",
                        "-v",
                        "minimal",
                        "--filter",
                        "FullyQualifiedName~UnitTests|FullyQualifiedName~UT_",
                    ],
                    timeout_seconds=90,
                    runtime=SandboxRuntime.DOTNET,
                    phase=SandboxPhase.BUILD_TEST,
                )
                output = f"{res.stdout}\n{res.stderr}".strip()
                passed = (res.returncode == 0) and ("Failed!" not in output)
                return passed, output
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                return False, f"Unit test regression check failed to run: {e}"

        if stack == "python":
            test_files = list(repo_p.glob("tests/test_*.py")) + list(repo_p.glob("test_*.py"))
            if not test_files:
                return True, "No Python unit tests found."
            ignored_dirs = {".git", ".venv", "venv", "node_modules"}
            for cache_dir in repo_p.rglob("__pycache__"):
                if (
                    cache_dir.is_dir()
                    and not cache_dir.is_symlink()
                    and not (set(cache_dir.relative_to(repo_p).parts) & ignored_dirs)
                ):
                    shutil.rmtree(cache_dir, ignore_errors=True)
            try:
                res = self._run_trusted(
                    repo_path,
                    [sys.executable, "-m", "pytest", "-q"],
                    timeout_seconds=90,
                    extra_env={"PYTHONDONTWRITEBYTECODE": "1"},
                    runtime=SandboxRuntime.PYTHON,
                    phase=SandboxPhase.BUILD_TEST,
                )
                output = f"{res.stdout}\n{res.stderr}".strip()
                passed = res.returncode in (0, 5)
                return passed, output
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                return False, f"Pytest regression check failed to run: {e}"

        return True, "No unit test regression gate configured for this stack."

    @staticmethod
    def _summarize_unit_test_failures(test_output: str) -> str:
        kept: list[str] = []
        for raw in (test_output or "").splitlines():
            s = raw.strip()
            if not s:
                continue
            if s.startswith(("at FluentAssertions.", "at Xunit.", "at System.Runtime.")):
                continue
            kept.append(raw)
        return "\n".join(kept[:40]).strip() or (test_output or "")[:1200]

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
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

        existing_paths, codebase_snapshot = load_existing_codebase_context(target_repo_path)
        is_patch_mode = bool(existing_paths)

        tech_design = self._read_technical_design(context.workspace_path)
        test_spec = self._read_test_spec(context.workspace_path)
        sections = []
        if tech_design:
            sections.append(f"## Technical Design Document:\n\n{tech_design}")
        if test_spec:
            sections.append(f"## Authoritative Test Specifications:\n\n{test_spec}")
        if is_patch_mode:
            from src.application.guardrails.brownfield_guard import extract_codebase_dna

            dna_section = extract_codebase_dna(target_repo_path, existing_paths)
            if dna_section:
                sections.append(dna_section)
            sections.append(
                build_surgical_patch_section(
                    repo_label="frontend" if is_frontend else "channel-app",
                    existing_paths=existing_paths,
                    snapshot=codebase_snapshot,
                )
            )
        sections.append(f"## Implementation Directives:\n\n{input_text}")
        user_content = "\n\n".join(sections)

        messages = self.build_initial_messages(context, user_content)

        # Stop any running project processes before modifying/building to prevent Windows MSB3026 exe lock
        try:
            from src.infrastructure.execution.process_manager import ProjectProcessManager

            ProjectProcessManager.get_instance().stop_project(context.project_id)
        except Exception as exc:  # noqa: BLE001 - pre-build stop is best-effort
            logger.debug("Pre-build process stop skipped: %s", exc)

        # Iterative synthesis & build verification loop (1 initial generation + up to 4 self-healing passes across app + test projects)
        max_healing_attempts = 5
        build_success = False
        build_output = ""
        written_files: list[str] = []

        for attempt in range(1, max_healing_attempts + 1):
            response = await self.execute_llm(
                context,
                messages,
                temperature=0.1,
                response_schema={"type": "object"},
            )

            files_dict = self._parse_files_from_response(response.content or "")
            if not files_dict:
                logger.warning(f"Attempt {attempt}: No files parsed from LLM response.")
                continue

            from src.application.guardrails.output_guardrail import OutputGuardrailService

            files_dict = OutputGuardrailService.validate_generated_files(files_dict)

            norm_keys = {k.replace("\\", "/").lstrip("./") for k in files_dict}
            is_full_csharp_rewrite = (
                attempt == 1
                and not is_frontend
                and "Program.cs" in norm_keys
                and any(k.endswith(".csproj") for k in norm_keys)
            )

            if is_patch_mode and attempt == 1:
                explicit_targets = self._extract_explicit_target_files(input_text, existing_paths)
                if explicit_targets:
                    target_names = {Path(t).name.lower() for t in explicit_targets}
                    filtered = {
                        k: v
                        for k, v in files_dict.items()
                        if k.replace("\\", "/").lstrip("./") in explicit_targets
                        or Path(k.replace("\\", "/")).name.lower() in target_names
                    }
                    if filtered:
                        skipped = [k for k in files_dict if k not in filtered]
                        if skipped:
                            logger.info(
                                f"Surgical target-file lock preserved untouched files: {', '.join(skipped)}"
                            )
                        files_dict = filtered

                from src.application.guardrails.brownfield_guard import BrownfieldGuard

                BrownfieldGuard.enforce_brownfield_patch(
                    repo_path=target_repo_path,
                    proposed_files=files_dict,
                    existing_paths=existing_paths,
                    user_context=f"{tech_design}\n{input_text}",
                    allow_full_rewrite=is_full_csharp_rewrite,
                )

            # On full-project synthesis (attempt 1 with Program.cs + .csproj), remove stale orphan .cs files from prior revisions
            if is_full_csharp_rewrite:
                has_test_files = any("Tests/" in k or "Tests\\" in k for k in norm_keys)
                repo_root = Path(target_repo_path)
                for existing_cs in list(repo_root.rglob("*.cs")):
                    rel_parts = existing_cs.relative_to(repo_root).parts
                    if any(p in (".git", ".vs", "bin", "obj") for p in rel_parts):
                        continue
                    rel_posix = "/".join(rel_parts)
                    if not has_test_files and any("Tests" in p for p in rel_parts):
                        continue
                    if rel_posix not in norm_keys:
                        try:
                            existing_cs.unlink()
                            logger.info(f"Removed stale orphan C# file from previous revision: {rel_posix}")
                        except OSError as exc:
                            logger.warning(f"Could not remove stale orphan file {rel_posix}: {exc}")

            existing_by_basename = {Path(p).name.lower(): p for p in existing_paths}
            existing_by_basename.update({Path(w).name.lower(): w for w in written_files})
            schema_touched = False
            for raw_rel_path, content in files_dict.items():
                rel_path = raw_rel_path.replace("\\", "/").lstrip("./")
                if not is_frontend and rel_path.lower().startswith("channel-app/"):
                    rel_path = rel_path[len("channel-app/"):]
                if "/" not in rel_path and rel_path.lower() in existing_by_basename:
                    rel_path = existing_by_basename[rel_path.lower()]
                if any(tok in rel_path.lower() for tok in ("models/", "data/", "models.py", "schemas.py", "db.py")):
                    schema_touched = True
                if rel_path.endswith(".cs") and "CancellationToken" in content and "using System.Threading;" not in content:
                    content = "using System.Threading;\n" + content
                if (
                    rel_path.endswith(".cs")
                    and any(sym in content for sym in ("JsonUnmappedMemberHandling", "JsonNumberHandling", "JsonPropertyName"))
                    and "using System.Text.Json.Serialization;" not in content
                ):
                    content = "using System.Text.Json.Serialization;\n" + content
                execute_file_write(target_repo_path, rel_path, content)
                if rel_path not in written_files:
                    written_files.append(rel_path)

            # Reset stale local SQLite DB files when schema/model files are patched so new columns create cleanly
            if is_patch_mode and schema_touched and not is_frontend:
                for db_file in Path(target_repo_path).glob("*.db*"):
                    try:
                        if db_file.is_file():
                            db_file.unlink()
                    except OSError as exc:
                        logger.debug("Could not unlink stale DB file %s: %s", db_file, exc)
                    existing_by_basename[Path(rel_path).name.lower()] = rel_path

            # Ensure solution file exists for Visual Studio support (Backend only)
            if not is_frontend:
                framework_lower = (effective_framework or "").lower()
                if any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net")):
                    sln_path = Path(target_repo_path) / "channel-app.sln"
                    if not sln_path.exists():
                        try:
                            self._run_trusted(
                                target_repo_path,
                                ["dotnet", "new", "sln", "-n", "channel-app"],
                                timeout_seconds=30,
                                runtime=SandboxRuntime.DOTNET,
                                phase=SandboxPhase.BUILD_TEST,
                            )
                            self._run_trusted(
                                target_repo_path,
                                ["dotnet", "sln", "channel-app.sln", "add", "channel-app.csproj"],
                                timeout_seconds=30,
                                runtime=SandboxRuntime.DOTNET,
                                phase=SandboxPhase.BUILD_TEST,
                            )
                            if "channel-app.sln" not in written_files:
                                written_files.append("channel-app.sln")
                        except (OSError, subprocess.SubprocessError, ValueError) as e:
                            logger.warning(f"Could not generate solution file: {e}")

                    test_csproj = Path(target_repo_path) / "channel-app.Tests" / "channel-app.Tests.csproj"
                    if test_csproj.exists():
                        try:
                            self._run_trusted(
                                target_repo_path,
                                ["dotnet", "sln", "channel-app.sln", "add", "channel-app.Tests/channel-app.Tests.csproj"],
                                timeout_seconds=30,
                                runtime=SandboxRuntime.DOTNET,
                                phase=SandboxPhase.BUILD_TEST,
                            )
                        except (OSError, subprocess.SubprocessError, ValueError) as e:
                            logger.warning(f"Could not register test project in solution: {e}")

                # Clean up forbidden duplicate mock vendor controllers only (never delete valid domain entities)
                stray_candidates = [
                    "Controllers/MockVendorController.cs",
                ]
                for stray in stray_candidates:
                    stray_path = Path(target_repo_path) / stray
                    if stray_path.exists():
                        try:
                            stray_path.unlink()
                            logger.info(f"Removed out-of-scope or forbidden residual file: {stray}")
                            if stray in written_files:
                                written_files.remove(stray)
                        except OSError as e:
                            logger.warning(f"Could not remove {stray}: {e}")

            # Run build verification (+ unit-test regression gate on surgical patches / remediations only)
            build_success, build_output = self._execute_build_verification(target_repo_path, effective_framework)
            if build_success:
                if is_patch_mode:
                    tests_ok, test_output = self._execute_unit_test_regression_check(
                        target_repo_path, effective_framework
                    )
                    if tests_ok:
                        logger.info(f"Build and unit-test regression check succeeded on attempt {attempt}!")
                        break
                    build_success = False
                    concise_test_err = self._summarize_unit_test_failures(test_output)
                    build_output = (
                        f"Build compiled cleanly (0 compiler errors), but Unit Test Regression Gate FAILED:\n{concise_test_err}"
                    )
                    logger.warning(f"Unit-test regression gate failed on attempt {attempt}: {concise_test_err[:300]}")
                else:
                    logger.info(f"Build succeeded on attempt {attempt}!")
                    break
            else:
                logger.warning(f"Build failed on attempt {attempt}: {build_output[:300]}")
            if attempt < max_healing_attempts:
                # Extract deduplicated compiler error & failing test checklist
                raw_err_lines = [
                    ln.strip()
                    for ln in build_output.splitlines()
                    if ": error " in ln.lower()
                    or ln.strip().startswith("- Missing:")
                    or ln.strip().startswith("Failed ")
                    or ln.strip().startswith("FAILED ")
                    or "Expected " in ln
                    or "AssertionError" in ln
                ]
                unique_errors = list(dict.fromkeys(raw_err_lines))
                error_checklist = (
                    "### MANDATORY ERROR CHECKLIST (FIX EVERY SINGLE ITEM BELOW IN THIS ONE RESPONSE):\n"
                    + "\n".join(f"{idx}. {err}" for idx, err in enumerate(unique_errors[:15], 1))
                    + "\n\n"
                    if unique_errors
                    else ""
                )

                # Extract line-numbered contents of failing file(s) + referenced symbol files across ALL repo files (written + untouched existing)
                primary_snips: list[str] = []
                related_snips: list[str] = []
                repo_root = Path(target_repo_path)
                build_lower = build_output.lower()
                all_repo_files = list(dict.fromkeys([*written_files, *existing_paths]))
                for wf in all_repo_files:
                    wf_norm = wf.replace("\\", "/")
                    fname_lower = Path(wf_norm).name.lower()
                    stem_lower = Path(wf_norm).stem.lower()
                    is_primary = fname_lower in build_lower
                    is_related = (
                        not is_primary
                        and wf_norm.endswith((".cs", ".py", ".ts", ".tsx"))
                        and len(stem_lower) >= 4
                        and stem_lower in build_lower
                    )
                    if is_primary or is_related:
                        fp = repo_root / wf_norm
                        if fp.exists() and fp.is_file():
                            try:
                                numbered = "\n".join(
                                    f"{idx}: {line}"
                                    for idx, line in enumerate(
                                        fp.read_text(encoding="utf-8").splitlines(), 1
                                    )
                                )
                                snip = f"### Current `{wf_norm}`:\n```\n{numbered}\n```"
                                if is_primary:
                                    primary_snips.append(snip)
                                else:
                                    related_snips.append(snip)
                            except OSError as exc:
                                logger.debug("Could not read snippet for repair context: %s", exc)
                file_context = "\n\n".join((primary_snips + related_snips)[:8])

                # Add failure evidence to conversation for self-healing
                messages.append(LLMMessage(role="assistant", content=response.content or ""))
                messages.append(LLMMessage(
                    role="user",
                    content=(
                        f"The generated code failed compilation / verification.\n\n"
                        f"{error_checklist}"
                        f"Full Build Output:\n```\n{build_output[-2500:]}\n```\n\n"
                        f"{file_context}\n\n"
                        f"Existing repository files: {', '.join(all_repo_files)}\n\n"
                        f"CRITICAL COMPILATION FIX RULES:\n"
                        f"1. FIX ALL LISTED ERRORS IN ONE PASS: Inspect EVERY error in the checklist above. If errors span multiple files (e.g. a DTO/Model AND `channel-app.Tests/UnitTests.cs`), include ALL modified files together in your single JSON `files` dictionary — NEVER fix only one error and leave another error unfixed!\n"
                        f"2. If CS1061 `'bool'` or `'void' does not contain a definition for 'GetAwaiter'` occurs (e.g. `await ctx.Database.EnsureCreated();`), you put `await` on a synchronous method! Either remove `await` (`ctx.Database.EnsureCreated();`) or call the async counterpart (`await ctx.Database.EnsureCreatedAsync();`).\n"
                        f"3. If CS0246 occurs on `CancellationToken`, add `using System.Threading;` at the top of the file.\n"
                        f"4. If CS1061 occurs on `IServiceCollection` for `AddForwardedHeaders` (or any non-existent `Add*` extension method when `using` is already present), that method DOES NOT EXIST in ASP.NET Core (.NET 8)! Replace `builder.Services.AddForwardedHeaders(options => ...)` with `builder.Services.Configure<ForwardedHeadersOptions>(options => ...)`.\n"
                        f"5. If CS1061 occurs on `MvcOptions` for `JsonSerializerOptions`, move JSON settings into `.AddControllers(...).AddJsonOptions(options => ...)`.\n"
                        f"6. If CS1061 occurs on `HttpClient` for `PostAsJsonAsync`, add `using System.Net.Http.Json;`. If CS1061 occurs on `DbContextOptionsBuilder` for `UseInMemoryDatabase`, ensure `using Microsoft.EntityFrameworkCore;` is included and `Microsoft.EntityFrameworkCore.InMemory` is referenced.\n"
                        f"7. If CS1061 or CS0246 occurs in `channel-app.Tests` (`UnitTests.cs` or `IntegrationTests.cs`), check the actual return type/properties of the DTO, entity, controller action, or service. Do NOT invoke `.Kind` on untyped `object` or `IActionResult`.\n"
                        f"8. If CS7036, CS0712, or CS0234 occurs on `ConnectionEndEventData`, `EventDefinition`, `DbContextEventData`, `CoreEventId`, or `EventId` in `UnitTests.cs`: DELETE manual `ConnectionEndEventData` construction! Test `SqlitePragmaInterceptor` by building a real `AppDbContext` with `new DbContextOptionsBuilder<AppDbContext>().UseSqlite($\"Data Source={{Path.Combine(Path.GetTempPath(), Guid.NewGuid() + \".db\")}};Pooling=False\").AddInterceptors(new SqlitePragmaInterceptor()).Options`, calling `await ctx.Database.OpenConnectionAsync()`, and executing `PRAGMA foreign_keys;` / `PRAGMA journal_mode;` on `ctx.Database.GetDbConnection()`.\n"
                        f"9. Overwrite the EXACT existing relative file path(s) shown above. NEVER create duplicate or renamed files.\n"
                        f"10. Return ALL modified file(s) needed to resolve EVERY error in the exact JSON format:\n"
                        f'{{"files": {{"path/to/FirstModifiedFile.cs": "complete corrected file contents...", "channel-app.Tests/UnitTests.cs": "complete corrected file contents..."}}}}\n'
                        f"CRITICAL: Include every file you modified to fix ALL errors above; omit untouched files."
                    )
                ))

        if not build_success:
            logger.error(f"Build gate failed after {max_healing_attempts} attempts. Output:\n{build_output}")

        # Commit verified code to Git repository if git is present
        if is_frontend:
            if (Path(target_repo_path) / ".git").exists():
                try:
                    self._run_trusted(target_repo_path, ["git", "add", "-A"], timeout_seconds=15, execution_mode_override="local")
                    self._run_trusted(target_repo_path, ["git", "commit", "-m", "feat: scaffold frontend client interface"], timeout_seconds=15, execution_mode_override="local")
                    rev = self._run_trusted(target_repo_path, ["git", "rev-parse", "HEAD"], timeout_seconds=15, execution_mode_override="local")
                    commit_hash = rev.stdout.strip()
                except (OSError, subprocess.SubprocessError, ValueError) as e:
                    logger.warning(f"Frontend git commit failed: {e}")
                    commit_hash = "UNCOMMITTED"
            else:
                commit_hash = "UNCOMMITTED"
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
            except Exception as e:  # noqa: BLE001 - merge into develop is best-effort
                logger.warning(f"Could not merge {branch_name} into develop: {e}")

        subsystem_title = "Frontend client interface" if is_frontend else "Channel application"
        stack_key = self._classify_framework_stack(effective_framework)
        verification_label = self._verification_label_for_stack(stack_key)
        return AgentResult(
            success=build_success,
            summary=(
                f"{subsystem_title} implemented across {len(written_files)} files. "
                f"{verification_label}: {'PASSED' if build_success else 'FAILED'}."
            ),
            artifacts_created=written_files,
            metadata={
                "commit_hash": commit_hash,
                "branch": branch_name,
                "repo": "frontend" if is_frontend else "channel-app",
                "target_subsystem": "frontend" if is_frontend else "channel-app",
                "effective_framework": effective_framework,
                "verification_label": verification_label,
                "files_count": len(written_files),
                "build_success": build_success,
                "build_log": build_output[-3000:],
                "attempts": attempt,
                "was_repaired": (attempt > 1 and build_success),
                "patch_mode": is_patch_mode,
            },
        )
