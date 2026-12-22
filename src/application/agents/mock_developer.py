import asyncio
import logging
import os
import py_compile
import re
import subprocess
import sys
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, RepositoryType, SandboxPhase, SandboxRuntime
from src.domain.text_utils import (
    build_surgical_patch_section,
    extract_json_object,
    load_existing_codebase_context,
)
from src.domain.tools import execute_file_write, get_file_write_tool
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMMessage, ToolDefinition

logger = logging.getLogger(__name__)


class MockVendorDeveloperAgent(BaseAgent):
    def __init__(
        self,
        resolver: LLMProviderResolver,
        git_service: GitService,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        super().__init__(
            agent_type=AgentType.MOCK_DEVELOPER,
            resolver=resolver,
            tracker=tracker,
            db=db,
        )
        self.git_service = git_service

    def get_system_prompt(self, context: AgentContext) -> str:
        return prompt_wrapper.get_system_prompt(self.agent_type, context)

    def get_tools(self) -> list[ToolDefinition]:
        return [get_file_write_tool()]

    def _read_technical_design(self, workspace_path: str) -> str:
        tdd_path = Path(workspace_path) / "docs" / "TECHNICAL_DESIGN.md"
        if tdd_path.exists():
            try:
                return tdd_path.read_text(encoding="utf-8")
            except OSError as exc:
                logger.debug("Could not read TDD file %s: %s", tdd_path, exc)
        return ""

    def _read_test_spec(self, workspace_path: str) -> str:
        spec_path = Path(workspace_path) / "docs" / "XUNIT_TEST_SPEC.md"
        if spec_path.exists():
            try:
                return spec_path.read_text(encoding="utf-8")
            except OSError as exc:
                logger.debug("Could not read test spec %s: %s", spec_path, exc)
        return ""

    _MOCK_REQUIRED_EXPLICIT_YES = re.compile(
        r"mock\s+vendor\s+api\s+required\*{0,2}\s*:\s*\*{0,2}\s*yes\b"
    )
    _MOCK_REQUIRED_EXPLICIT_NO = re.compile(
        r"mock\s+vendor\s+api\s+required\*{0,2}\s*:\s*\*{0,2}\s*no\b"
    )
    _MOCK_FRAMEWORK_DECL = re.compile(
        r"mock\s+vendor\s+framework\*{0,2}\s*:\s*\*{0,2}\s*`?([a-z0-9_.\-\s/+]+)`?"
    )

    _MOCK_SKIP_PATTERNS = (
        re.compile(
            r"\b(?:agent\s*2|mock\s+api\s+developer|mock\s+vendor(?:\s+api)?)\b[^\n.]{0,80}\b(?:skipped|not\s+applicable|bypassed|excluded|not\s+required|disabled)\b"
        ),
        re.compile(
            r"\b(?:no|without|skip|bypass|exclude)\b[^\n.]{0,40}\b(?:mock\s+vendor|third[- ]party\s+vendor|external\s+vendor|agent\s*2)\b"
        ),
        re.compile(
            r"\b(?:mock\s+vendor(?:\s+api)?|agent\s*2)\b[^\n.]{0,30}:\s*(?:none|n/a|not\s+applicable|skipped|disabled)\b"
        ),
    )

    @staticmethod
    def normalize_framework(raw_framework: str | None) -> str:
        fw = (raw_framework or "").lower()
        if any(k in fw for k in ("cs", "csharp", "dotnet", "asp.net", ".net")):
            return "DOTNET_CSHARP"
        if any(k in fw for k in ("node", "express", "type", "ts", "js", "next")):
            return "NODE_EXPRESS"
        return "PYTHON_FASTAPI"

    @classmethod
    def resolve_mock_framework(cls, tdd_text: str, default_framework: str | None = None) -> str:
        if tdd_text:
            match = cls._MOCK_FRAMEWORK_DECL.search(tdd_text.lower())
            if match:
                declared = match.group(1).strip()
                if declared and not declared.startswith("none") and not declared.startswith("n/a"):
                    return cls.normalize_framework(declared)
        return cls.normalize_framework(default_framework)

    @classmethod
    def is_vendor_mock_skipped(cls, text: str) -> bool:
        if not text:
            return True
        lower = text.lower()
        if cls._MOCK_REQUIRED_EXPLICIT_YES.search(lower):
            return False
        if cls._MOCK_REQUIRED_EXPLICIT_NO.search(lower):
            return True
        if any(pattern.search(lower) for pattern in cls._MOCK_SKIP_PATTERNS):
            return True
        vendor_indicators = (
            "mock vendor",
            "vendor api",
            "external vendor",
            "third-party api",
            "third party api",
            "third-party",
            "third party",
            "upstream service",
            "banking core",
            "core banking",
            "payment gateway",
            "1link",
            "external mock",
            "mock endpoint",
            "vendor",
        )
        return not any(v in lower for v in vendor_indicators)

    @staticmethod
    def ensure_csharp_test_exclusion(repo_path: str) -> bool:
        root = Path(repo_path)
        changed = False
        for csproj in root.glob("*.csproj"):
            name_lower = csproj.name.lower()
            if name_lower.endswith(("tests.csproj", "test.csproj")):
                continue
            tests_dirs = [d.name for d in root.iterdir() if d.is_dir() and "tests" in d.name.lower()]
            if not tests_dirs:
                continue
            text = csproj.read_text(encoding="utf-8")
            if "DefaultItemExcludes" in text and all(td in text for td in tests_dirs):
                continue
            exclude = ";".join(f"{td}/**" for td in tests_dirs)
            tag = f"<DefaultItemExcludes>$(DefaultItemExcludes);{exclude}</DefaultItemExcludes>"
            if "</PropertyGroup>" in text:
                text = text.replace("</PropertyGroup>", f"  {tag}\n  </PropertyGroup>", 1)
                csproj.write_text(text, encoding="utf-8")
                changed = True
        return changed

    @staticmethod
    def _run_trusted(
        repo_path: str,
        cmd: list[str],
        timeout_seconds: int = 90,
        *,
        runtime: SandboxRuntime | None = None,
        phase: SandboxPhase = SandboxPhase.BUILD_TEST,
    ) -> subprocess.CompletedProcess[str]:
        repo_p = Path(repo_path).resolve()
        pm = ProjectProcessManager(base_workspace_dir=str(repo_p.parent))
        return pm.run_trusted_command(
            cmd=cmd,
            cwd=repo_p,
            timeout_seconds=timeout_seconds,
            runtime=runtime,
            phase=phase,
            subsystem="mock",
        )

    def _verify_mock_build_and_tests(
        self, repo_path: str, effective_framework: str
    ) -> tuple[bool, bool, str]:
        root = Path(repo_path)
        logs: list[str] = []

        if effective_framework == "DOTNET_CSHARP":
            csproj_files = [
                p for p in root.glob("*.csproj") if not p.name.lower().endswith(".tests.csproj")
            ]
            if not csproj_files:
                return False, False, "No .csproj found in mock-vendor-api repository."

            main_csproj = csproj_files[0]
            build_proc = self._run_trusted(
                repo_path,
                ["dotnet", "build", str(main_csproj)],
                timeout_seconds=120,
                runtime=SandboxRuntime.DOTNET,
                phase=SandboxPhase.BUILD_TEST,
            )
            build_out = (build_proc.stdout or "") + "\n" + (build_proc.stderr or "")
            logs.append(build_out.strip())
            if build_proc.returncode != 0:
                return False, False, "\n".join(logs)

            test_csprojs = list(root.rglob("*Tests*.csproj"))
            if test_csprojs:
                test_proc = self._run_trusted(
                    repo_path,
                    ["dotnet", "test", str(test_csprojs[0])],
                    timeout_seconds=120,
                    runtime=SandboxRuntime.DOTNET,
                    phase=SandboxPhase.BUILD_TEST,
                )
                test_out = (test_proc.stdout or "") + "\n" + (test_proc.stderr or "")
                logs.append(test_out.strip())
                if test_proc.returncode != 0:
                    return True, False, "\n".join(logs)
            return True, True, "\n".join(logs)

        if effective_framework == "NODE_EXPRESS":
            server_js = root / "server.js"
            if not server_js.exists():
                js_files = list(root.glob("*.js"))
                server_js = js_files[0] if js_files else server_js
            if server_js.exists():
                chk = self._run_trusted(
                    repo_path,
                    ["node", "--check", str(server_js)],
                    timeout_seconds=30,
                    runtime=SandboxRuntime.NODE,
                    phase=SandboxPhase.BUILD_TEST,
                )
                out = (chk.stdout or "") + "\n" + (chk.stderr or "")
                logs.append(out.strip())
                if chk.returncode != 0:
                    return False, False, "\n".join(logs)
            test_js = root / "server.test.js"
            if test_js.exists():
                tproc = self._run_trusted(
                    repo_path,
                    ["node", "--test", str(test_js)],
                    timeout_seconds=60,
                    runtime=SandboxRuntime.NODE,
                    phase=SandboxPhase.BUILD_TEST,
                )
                tout = (tproc.stdout or "") + "\n" + (tproc.stderr or "")
                logs.append(tout.strip())
                if tproc.returncode != 0:
                    return True, False, "\n".join(logs)
            return True, True, "\n".join(logs)

        # PYTHON_FASTAPI
        py_files = list(root.rglob("*.py"))
        for pf in py_files:
            try:
                py_compile.compile(str(pf), doraise=True)
            except py_compile.PyCompileError as exc:
                return False, False, f"SyntaxError in {pf.name}: {exc}"

        test_py_files = list(root.glob("test_*.py"))
        if test_py_files:
            tproc = self._run_trusted(
                repo_path,
                [sys.executable, "-m", "pytest", "-q", "-p", "no:langsmith"],
                timeout_seconds=60,
                runtime=SandboxRuntime.PYTHON,
                phase=SandboxPhase.BUILD_TEST,
            )
            tout = (tproc.stdout or "") + "\n" + (tproc.stderr or "")
            logs.append(tout.strip())
            if tproc.returncode != 0:
                return True, False, "\n".join(logs)

        return True, True, "\n".join(logs)

    async def _verify_mock_live_swagger(
        self, context: AgentContext, effective_framework: str
    ) -> tuple[bool, str | None]:
        from src.infrastructure.execution.process_manager import ProjectProcessManager

        ws_p = Path(context.workspace_path).resolve()
        base_dir = str(ws_p.parent) if ws_p.name == str(context.project_id) else str(ws_p)
        pm = ProjectProcessManager.get_instance(base_workspace_dir=base_dir)
        try:
            pm.stop_project(context.project_id, subsystem="mock-vendor-api")
            launch = pm.start_project(
                project_id=context.project_id,
                target_framework=effective_framework,
                subsystem="mock-vendor-api",
            )
            info = launch.get("info") or {}
            port = info.get("port")
            swagger_url = info.get("url")
            if not port:
                return False, None

            base_url = f"http://127.0.0.1:{port}"
            spec_paths = (
                ("/swagger/v1/swagger.json", "/health")
                if effective_framework == "DOTNET_CSHARP"
                else ("/openapi.json", "/swagger.json", "/health")
            )
            async with httpx.AsyncClient(timeout=2.0) as client:
                for _ in range(20):
                    health_ok = False
                    spec_ok = False
                    try:
                        h = await client.get(f"{base_url}/health")
                        health_ok = h.status_code == 200
                    except (httpx.HTTPError, OSError):
                        health_ok = False
                    for sp in spec_paths:
                        try:
                            r = await client.get(f"{base_url}{sp}")
                            if r.status_code == 200:
                                spec_ok = True
                                break
                        except (httpx.HTTPError, OSError):
                            spec_ok = False
                    if health_ok and spec_ok:
                        return True, swagger_url
                    await asyncio.sleep(0.5)
            return False, swagger_url
        except Exception as exc:  # noqa: BLE001 - smoke check returns False on any failure
            logger.warning(f"Live Swagger smoke check for mock-vendor-api failed: {exc}")
            return False, None

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        workspace_tdd = self._read_technical_design(context.workspace_path)
        test_spec = self._read_test_spec(context.workspace_path)
        tdd_for_detection = workspace_tdd or input_text

        if self.is_vendor_mock_skipped(tdd_for_detection):
            return AgentResult(
                success=True,
                summary="Agent 2 skipped: Specification confirms no mock vendor APIs are required.",
                artifacts_created=[],
                metadata={"skipped": True, "branch": "skipped"},
            )

        explicit_override = (
            context.additional_metadata.get("mock_framework")
            if context.additional_metadata
            else None
        )
        effective_framework = (
            self.normalize_framework(explicit_override)
            if explicit_override
            else self.resolve_mock_framework(tdd_for_detection, context.target_framework)
        )
        context.additional_metadata["mock_framework"] = effective_framework

        if input_text and "Technical Design" in input_text:
            user_prompt = input_text
            if test_spec and "MT-01" not in user_prompt and "Test Specification" not in user_prompt:
                user_prompt = f"{user_prompt}\n\n## Authoritative Test Specifications:\n\n{test_spec}"
        else:
            source_tdd = workspace_tdd or input_text
            user_prompt = prompt_wrapper.build_mock_developer_user_prompt(
                workspace_tdd=source_tdd,
                target_framework=effective_framework,
                test_spec=test_spec,
            )

        mock_repo_path = self.git_service.get_repository_path(
            project_id=context.project_id,
            repo_type=RepositoryType.MOCK_VENDOR_API,
        )
        branch_name = f"feature/mock-apis-{context.task_id.hex[:8]}"
        self.git_service.create_branch(
            project_id=context.project_id,
            repo_type=RepositoryType.MOCK_VENDOR_API,
            branch_name=branch_name,
            base_branch="develop",
        )

        existing_paths, codebase_snapshot = load_existing_codebase_context(mock_repo_path)
        is_patch_mode = bool(existing_paths)
        if is_patch_mode:
            user_prompt = (
                f"{user_prompt}\n\n"
                + build_surgical_patch_section(
                    repo_label="mock-vendor-api",
                    existing_paths=existing_paths,
                    snapshot=codebase_snapshot,
                )
            )

        messages = self.build_initial_messages(context, user_prompt)
        max_attempts = 3
        artifacts: list[str] = []
        build_success = False
        tests_passed = False
        build_log = ""
        attempts_taken = 0

        for attempt in range(1, max_attempts + 1):
            attempts_taken = attempt
            response = await self.execute_llm(
                context,
                messages,
                temperature=0.15,
                response_schema={"type": "object"},
            )

            content_data = extract_json_object(response.content or "") or {}
            files_dict = content_data.get("files", {})
            if not files_dict:
                logger.warning(f"Agent 2 attempt {attempt}: no files parsed from LLM response.")
                build_log = (
                    f"Attempt {attempt}: LLM response did not contain valid JSON with a top-level 'files' dictionary."
                )
                messages.append(
                    LLMMessage(
                        role="user",
                        content="Your previous response was not valid JSON with a top-level `files` dictionary. Return ONLY a single valid JSON object: {\"files\": {\"Program.cs\": \"...\"}} with properly escaped strings and no markdown prose.",
                    )
                )
                continue

            from src.application.guardrails.output_guardrail import OutputGuardrailService

            files_dict = OutputGuardrailService.validate_generated_files(files_dict)

            existing_by_basename = {Path(p).name.lower(): p for p in existing_paths}
            existing_by_basename.update({Path(a).name.lower(): a for a in artifacts})
            for raw_rel_path, content in files_dict.items():
                rel_path = raw_rel_path.replace("\\", "/").lstrip("./")
                if rel_path.lower().startswith("mock-vendor-api/"):
                    rel_path = rel_path[len("mock-vendor-api/"):]
                # Prevent duplicate root file when LLM omits subfolder on a self-healing patch (e.g. MockDtos.cs -> DTOs/MockDtos.cs)
                if "/" not in rel_path and rel_path.lower() in existing_by_basename:
                    rel_path = existing_by_basename[rel_path.lower()]
                if (
                    rel_path.endswith(".cs")
                    and "CancellationToken" in content
                    and "using System.Threading;" not in content
                ):
                    content = "using System.Threading;\n" + content
                execute_file_write(mock_repo_path, rel_path, content)
                if rel_path not in artifacts:
                    artifacts.append(rel_path)
                    existing_by_basename[Path(rel_path).name.lower()] = rel_path

            if effective_framework == "DOTNET_CSHARP":
                try:
                    self.ensure_csharp_test_exclusion(mock_repo_path)
                except OSError as exc:
                    logger.warning(f"Could not enforce test exclusion in mock csproj: {exc}")
                sln_path = Path(mock_repo_path) / "mock-vendor-api.sln"
                if not sln_path.exists():
                    try:
                        self._run_trusted(
                            mock_repo_path,
                            ["dotnet", "new", "sln", "-n", "mock-vendor-api"],
                            timeout_seconds=30,
                            runtime=SandboxRuntime.DOTNET,
                            phase=SandboxPhase.BUILD_TEST,
                        )
                        for csproj in Path(mock_repo_path).rglob("*.csproj"):
                            self._run_trusted(
                                mock_repo_path,
                                ["dotnet", "sln", "mock-vendor-api.sln", "add", str(csproj)],
                                timeout_seconds=30,
                                runtime=SandboxRuntime.DOTNET,
                                phase=SandboxPhase.BUILD_TEST,
                            )
                    except (OSError, subprocess.SubprocessError, ValueError) as exc:
                        logger.warning(f"Could not create mock-vendor-api.sln: {exc}")

            try:
                build_success, tests_passed, build_log = self._verify_mock_build_and_tests(
                    mock_repo_path, effective_framework
                )
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                build_success, tests_passed, build_log = False, False, str(exc)

            if build_success and tests_passed:
                break

            if attempt < max_attempts:
                failure_kind = "compilation/syntax" if not build_success else "unit test"
                # Collect exact line-numbered contents of failing file(s) so LLM patches only the broken lines
                failing_snips: list[str] = []
                repo_root = Path(mock_repo_path)
                for art in artifacts:
                    art_norm = art.replace("\\", "/")
                    if Path(art_norm).name.lower() in build_log.lower():
                        fp = repo_root / art_norm
                        if fp.exists() and fp.is_file():
                            try:
                                numbered = "\n".join(
                                    f"{idx}: {line}"
                                    for idx, line in enumerate(
                                        fp.read_text(encoding="utf-8").splitlines(), 1
                                    )
                                )
                                failing_snips.append(f"### Current `{art_norm}`:\n```\n{numbered}\n```")
                            except OSError as exc:
                                logger.debug("Could not read failing snippet %s: %s", art_norm, exc)
                file_context = "\n\n".join(failing_snips[:3])
                if effective_framework == "DOTNET_CSHARP" and any(
                    c.name.lower().endswith(".csproj") and c.name.lower() in build_log.lower()
                    for c in repo_root.glob("*.csproj")
                ):
                    for c in repo_root.glob("*.csproj"):
                        if c.name.lower() in build_log.lower() and not c.name.lower().endswith("tests.csproj"):
                            try:
                                file_context += f"\n\n### Current `{c.name}`:\n```\n{c.read_text(encoding='utf-8')}\n```"
                            except OSError as exc:
                                logger.debug("Could not read csproj %s: %s", c.name, exc)
                messages.append(LLMMessage(role="assistant", content=response.content or ""))
                messages.append(
                    LLMMessage(
                        role="user",
                        content=(
                            f"Verification failed ({failure_kind} error) on attempt {attempt}/{max_attempts}.\n\n"
                            f"Exact Diagnostics:\n```\n{build_log[-2500:]}\n```\n\n"
                            f"{file_context}\n\n"
                            f"Existing repository files: {', '.join(artifacts)}\n\n"
                            f"CRITICAL FIX RULES:\n"
                            f"1. Fix ONLY the exact error(s) above.\n"
                            f"2. Overwrite the EXACT existing relative path(s) (e.g. `DTOs/MockDtos.cs`). NEVER create duplicate or renamed files.\n"
                            f"3. Return ONLY the modified file(s) in JSON: `{{\"files\": {{\"path/to/File\": \"complete corrected contents\"}}}}`."
                        ),
                    )
                )

        commit_hash = self.git_service.commit_changes(
            project_id=context.project_id,
            repo_type=RepositoryType.MOCK_VENDOR_API,
            message=f"feat: implement {effective_framework} vendor api mocks for task {context.task_id.hex[:8]}",
        )
        try:
            self.git_service.merge_branch(
                project_id=context.project_id,
                repo_type=RepositoryType.MOCK_VENDOR_API,
                source_branch=branch_name,
                target_branch="develop",
            )
        except Exception as exc:  # noqa: BLE001 - merge into develop is best-effort
            logger.warning("Could not merge mock branch into develop: %s", exc)

        swagger_verified = False
        swagger_url = None
        if build_success and tests_passed and not os.environ.get("PYTEST_CURRENT_TEST"):
            swagger_verified, swagger_url = await self._verify_mock_live_swagger(
                context, effective_framework
            )

        was_repaired = build_success and tests_passed and attempts_taken > 1
        status_label = "PASSED" if (build_success and tests_passed) else "FAILED"
        return AgentResult(
            success=True,
            summary=f"Vendor API mocks ({effective_framework}) implemented across {len(artifacts)} files — Build & Tests: {status_label}.",
            artifacts_created=artifacts,
            metadata={
                "commit_hash": commit_hash,
                "branch": branch_name,
                "repo": "mock-vendor-api",
                "effective_framework": effective_framework,
                "build_success": build_success,
                "tests_passed": tests_passed,
                "swagger_verified": swagger_verified,
                "swagger_url": swagger_url,
                "attempts": attempts_taken,
                "was_repaired": was_repaired,
                "build_log": build_log[-3000:],
                "patch_mode": is_patch_mode,
            },
        )
