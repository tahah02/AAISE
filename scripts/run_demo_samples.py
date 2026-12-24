from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.application.orchestration.orchestrator_service import OrchestratorService  # noqa: E402
from src.domain.enums import AgentType, LLMProvider, RepositoryType  # noqa: E402
from src.infrastructure.config import settings  # noqa: E402
from src.infrastructure.db.models import (  # noqa: E402
    Base,
    DefectORM,
    GitReleaseManifestORM,
    HumanApprovalORM,
    LLMInvocationORM,
    ProjectAgentConfigORM,
    ProjectORM,
    SecurityFindingORM,
    SecurityScanORM,
    TestCaseORM,
    TestResultORM,
    TestRunORM,
    TokenUsageORM,
    WorkflowRunORM,
)
from src.infrastructure.git.git_service import GitService  # noqa: E402
from src.infrastructure.llm.litellm_adapter import LiteLLMAdapter  # noqa: E402
from src.infrastructure.llm.ollama_adapter import OllamaAdapter  # noqa: E402
from src.infrastructure.llm.provider_resolver import LLMProviderResolver  # noqa: E402
from src.infrastructure.llm.token_tracker import TokenTrackerService  # noqa: E402
from src.infrastructure.logging_sanitizer import redact_sensitive_text  # noqa: E402
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse  # noqa: E402

_EXCLUDED_DIR_NAMES = frozenset({
    ".git",
    ".vs",
    "bin",
    "obj",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "TestResults",
})
_EXCLUDED_FILE_SUFFIXES = (".db", ".db-shm", ".db-wal", ".sqlite", ".sqlite3", ".pyc")
_EXCLUDED_FILE_NAMES = frozenset({".env"})


@dataclass(frozen=True)
class SampleSpec:
    sample_id: str
    slug: str
    project_name: str
    target_framework: str
    enable_mock_vendor: bool
    enable_qa: bool
    enable_security: bool
    brownfield_source_slug: str | None = None


SAMPLE_REGISTRY: dict[str, SampleSpec] = {
    "01": SampleSpec(
        sample_id="01",
        slug="01-simple-crud-api",
        project_name="Student Registration CRUD API",
        target_framework="DOTNET_CSHARP",
        enable_mock_vendor=False,
        enable_qa=True,
        enable_security=True,
    ),
    "02": SampleSpec(
        sample_id="02",
        slug="02-vendor-integration-api",
        project_name="Beneficiary Transfer Vendor API",
        target_framework="DOTNET_CSHARP",
        enable_mock_vendor=True,
        enable_qa=True,
        enable_security=True,
    ),
    "03": SampleSpec(
        sample_id="03",
        slug="03-brownfield-patch",
        project_name="Student Registration Brownfield Patch",
        target_framework="DOTNET_CSHARP",
        enable_mock_vendor=False,
        enable_qa=True,
        enable_security=True,
        brownfield_source_slug="01-simple-crud-api",
    ),
}


class RecordingLLMGateway(ILLMGateway):
    def __init__(self, inner: ILLMGateway) -> None:
        self._inner = inner
        self.entries: list[dict[str, Any]] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        call_index = len(self.entries) + 1
        started_at = datetime.now(UTC).isoformat()
        sanitized_messages = [
            {"role": m.role, "content": redact_sensitive_text(m.content)}
            for m in request.messages
        ]
        try:
            response = await self._inner.complete(request)
        except Exception as exc:
            self.entries.append({
                "call_index": call_index,
                "timestamp_utc": started_at,
                "agent_key": request.agent_key,
                "workflow_run_id": request.workflow_run_id,
                "request": {
                    "provider": request.provider.value,
                    "model": request.model,
                    "temperature": request.temperature,
                    "max_tokens": request.max_tokens,
                    "messages": sanitized_messages,
                },
                "error": redact_sensitive_text(f"{type(exc).__name__}: {exc}"),
            })
            raise

        self.entries.append({
            "call_index": call_index,
            "timestamp_utc": started_at,
            "agent_key": request.agent_key,
            "workflow_run_id": request.workflow_run_id,
            "request": {
                "provider": request.provider.value,
                "model": request.model,
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
                "messages": sanitized_messages,
            },
            "response": {
                "provider": response.provider.value,
                "model": response.model,
                "content": redact_sensitive_text(response.content or ""),
                "tool_calls": [tc.model_dump() for tc in (response.tool_calls or [])],
                "usage": response.usage.model_dump(),
                "latency_ms": response.latency_ms,
                "finish_reason": response.finish_reason,
            },
        })
        return response

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return await self._inner.list_models(provider)


def export_clean_tree(src_dir: Path, dst_dir: Path, *, clean_dst: bool = True) -> list[str]:
    if clean_dst and dst_dir.exists():
        shutil.rmtree(dst_dir)
    if not src_dir.exists():
        return []

    exported: list[str] = []
    for item in sorted(src_dir.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(src_dir)
        if any(part in _EXCLUDED_DIR_NAMES for part in rel.parts):
            continue
        if rel.name in _EXCLUDED_FILE_NAMES or rel.name.lower().endswith(_EXCLUDED_FILE_SUFFIXES):
            continue
        target = dst_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        exported.append(rel.as_posix())
    return exported


def run_independent_dotnet_verification(repo_dir: Path) -> tuple[bool, str]:
    if not repo_dir.exists():
        return False, f"Repository directory does not exist: {repo_dir}"

    csprojs = [
        p
        for p in sorted(repo_dir.rglob("*.csproj"))
        if not any(part in _EXCLUDED_DIR_NAMES for part in p.relative_to(repo_dir).parts)
    ]
    if not csprojs:
        return False, "No .csproj found in generated C# repository."

    sln_files = sorted(repo_dir.glob("*.sln"))
    build_target = str(sln_files[0].name if sln_files else csprojs[0].relative_to(repo_dir))
    logs: list[str] = []

    build_proc = subprocess.run(
        ["dotnet", "build", build_target, "--nologo", "-v", "minimal"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    logs.append(f"$ dotnet build {build_target} --nologo -v minimal (exit {build_proc.returncode})")
    if build_proc.stdout.strip():
        logs.append(build_proc.stdout.strip())
    if build_proc.stderr.strip():
        logs.append(build_proc.stderr.strip())
    if build_proc.returncode != 0:
        return False, "\n".join(logs)

    test_csprojs = [
        p for p in csprojs if "test" in p.stem.lower() or "test" in p.parent.name.lower()
    ]
    if not test_csprojs:
        logs.append("No dedicated xUnit test project found; build verification passed.")
        return True, "\n".join(logs)

    all_tests_ok = True
    for test_proj in test_csprojs:
        rel_proj = str(test_proj.relative_to(repo_dir))
        test_proc = subprocess.run(
            ["dotnet", "test", rel_proj, "--no-build", "--nologo", "-v", "minimal"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        logs.append(
            f"\n$ dotnet test {rel_proj} --no-build --nologo -v minimal "
            f"(exit {test_proc.returncode})"
        )
        if test_proc.stdout.strip():
            logs.append(test_proc.stdout.strip())
        if test_proc.stderr.strip():
            logs.append(test_proc.stderr.strip())
        if test_proc.returncode != 0:
            all_tests_ok = False

    return all_tests_ok, "\n".join(logs)


def _create_isolated_session(db_path: Path) -> tuple[Session, Any]:
    db_url = f"sqlite:///{db_path.resolve().as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    return factory(), engine


def _seed_brownfield_baseline(
    git_service: GitService,
    project_id: uuid.UUID,
    baseline_dir: Path,
) -> str:
    if not baseline_dir.exists() or not any(baseline_dir.iterdir()):
        raise FileNotFoundError(
            f"Brownfield baseline directory is missing or empty: {baseline_dir}. "
            "Run sample 01 first or pass --baseline-dir."
        )
    repo_path = Path(git_service.init_repository(project_id, RepositoryType.CHANNEL_APP))
    exported = export_clean_tree(baseline_dir, repo_path, clean_dst=False)
    if not exported:
        raise FileNotFoundError(f"No source files found in brownfield baseline: {baseline_dir}")
    return git_service.commit_changes(
        project_id=project_id,
        repo_type=RepositoryType.CHANNEL_APP,
        message="feat: seed baseline Student Registration API for brownfield patch",
    )


def _capture_git_diff(repo_dir: Path, base_commit: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "safe.directory=*", "diff", base_commit, "HEAD"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return redact_sensitive_text(proc.stdout or proc.stderr or "")


def _collect_qa_report(session: Session, project_id: uuid.UUID) -> dict[str, Any]:
    runs = (
        session.query(TestRunORM)
        .filter_by(project_id=project_id)
        .order_by(TestRunORM.executed_at.asc())
        .all()
    )
    defects = (
        session.query(DefectORM)
        .filter_by(project_id=project_id)
        .order_by(DefectORM.created_at.asc())
        .all()
    )
    run_items: list[dict[str, Any]] = []
    for run in runs:
        results = (
            session.query(TestResultORM, TestCaseORM)
            .join(TestCaseORM, TestResultORM.test_case_id == TestCaseORM.id)
            .filter(TestResultORM.test_run_id == run.id)
            .all()
        )
        run_items.append({
            "test_run_id": str(run.id),
            "execution_type": run.execution_type,
            "status": run.status,
            "passed_count": run.passed_count,
            "failed_count": run.failed_count,
            "executed_at": run.executed_at.isoformat() if run.executed_at else None,
            "results": [
                {
                    "test_key": tc.test_key,
                    "category": tc.category,
                    "http_method": tc.http_method,
                    "endpoint": tc.endpoint,
                    "expected_status": tc.expected_status,
                    "actual_status_code": res.actual_status_code,
                    "status": res.status,
                    "response_excerpt": redact_sensitive_text((res.response_body or "")[:400]),
                }
                for res, tc in results
            ],
        })
    return {
        "test_runs": run_items,
        "defects": [
            {
                "id": str(d.id),
                "assigned_agent": d.assigned_agent,
                "severity": d.severity,
                "status": d.status,
                "description": redact_sensitive_text(d.description),
            }
            for d in defects
        ],
    }


def _collect_security_report(session: Session, project_id: uuid.UUID) -> dict[str, Any]:
    scans = (
        session.query(SecurityScanORM)
        .filter_by(project_id=project_id)
        .order_by(SecurityScanORM.scanned_at.asc())
        .all()
    )
    scan_items: list[dict[str, Any]] = []
    for scan in scans:
        findings = (
            session.query(SecurityFindingORM)
            .filter_by(security_scan_id=scan.id)
            .order_by(SecurityFindingORM.discovered_at.asc())
            .all()
        )
        scan_items.append({
            "security_scan_id": str(scan.id),
            "scanner_type": scan.scanner_type,
            "status": scan.status,
            "scanned_at": scan.scanned_at.isoformat() if scan.scanned_at else None,
            "findings": [
                {
                    "severity": f.severity,
                    "vulnerability_type": f.vulnerability_type,
                    "target_repo": f.target_repo,
                    "file_path": f.file_path,
                    "line_number": f.line_number,
                    "status": f.status,
                    "description": redact_sensitive_text(f.description),
                    "remediation_advice": redact_sensitive_text(f.remediation_advice),
                }
                for f in findings
            ],
        })
    return {"security_scans": scan_items}


def _collect_token_totals(session: Session) -> dict[str, Any]:
    rows = (
        session.query(LLMInvocationORM, TokenUsageORM)
        .outerjoin(TokenUsageORM, TokenUsageORM.llm_invocation_id == LLMInvocationORM.id)
        .all()
    )
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    estimated_cost = 0.0
    invocations = 0
    for _inv, usage in rows:
        invocations += 1
        if usage is not None:
            prompt_tokens += int(usage.prompt_tokens or 0)
            completion_tokens += int(usage.completion_tokens or 0)
            total_tokens += int(usage.total_tokens or 0)
            estimated_cost += float(usage.estimated_cost_usd or 0.0)
    return {
        "invocations": invocations,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": round(estimated_cost, 6),
    }


def _render_sample_readme(
    spec: SampleSpec,
    provider: str,
    model: str,
    summary: dict[str, Any],
) -> str:
    repro_cmd = (
        f"python scripts/run_demo_samples.py --sample {spec.sample_id} "
        f"--provider {provider} --model {model}"
    )
    return (
        f"# Sample {spec.sample_id} — {spec.project_name}\n\n"
        f"- **Framework**: `{spec.target_framework}`\n"
        f"- **LLM Provider / Model**: `{provider}` / `{model}`\n"
        f"- **Agent 2 (Mock Vendor)**: `{'ENABLED' if spec.enable_mock_vendor else 'DISABLED'}`\n"
        f"- **Workflow Final Phase**: `{summary['final_phase']}` "
        f"(`is_completed={summary['is_completed']}`)\n"
        f"- **Build Verification**: `{'PASSED' if summary['build_verified'] else 'FAILED'}`\n"
        f"- **QA Status**: `{summary['qa_status']}`\n"
        f"- **Security Status**: `{summary['security_status']}`\n"
        f"- **Recorded LLM Calls**: `{summary['llm_calls_recorded']}` "
        f"(total tokens: `{summary['token_totals']['total_tokens']}`)\n\n"
        f"## Reproduce\n\n"
        f"```bash\n"
        f"{repro_cmd}\n"
        f"```\n\n"
        f"## Captured Evidence\n\n"
        f"- `BRD.md` — Input business requirements\n"
        f"- `generated/docs/` — Agent 1 Technical Design, Test Spec, and OpenAPI contract\n"
        f"- `generated/channel-app/` — Generated C# ASP.NET Core application & unit tests\n"
        + (
            "- `generated/mock-vendor-api/` — Agent 2 generated Core Banking mock vendor API\n"
            if spec.enable_mock_vendor
            else ""
        )
        + "- `evidence/llm_transcript.json` — Sanitized prompts, responses, tokens & latencies\n"
        "- `evidence/workflow_summary.json` — Phases, approvals, commits & release manifest\n"
        "- `evidence/build_and_test.log` — Compiler & xUnit CLI verification output\n"
        "- `evidence/qa_report.json` — Agent 4 black-box HTTP test runs & defects\n"
        "- `evidence/security_report.json` — Agent 5 SAST & semantic security findings\n"
        + (
            "- `evidence/brownfield_patch.diff` — Exact Git diff applied to the baseline repo\n"
            if spec.brownfield_source_slug
            else ""
        )
    )


async def run_sample(
    sample_id: str,
    *,
    provider: str = "gemini",
    model: str = "gemini-3.5-flash-lite",
    execution_mode: str = "local",
    output_root: Path | None = None,
    baseline_dir: Path | None = None,
    max_approval_steps: int = 10,
    gateway_override: ILLMGateway | None = None,
    run_dotnet_verify: bool = True,
) -> dict[str, Any]:
    if sample_id not in SAMPLE_REGISTRY:
        valid = sorted(SAMPLE_REGISTRY)
        raise ValueError(f"Unknown sample_id '{sample_id}'. Expected one of: {valid}")

    spec = SAMPLE_REGISTRY[sample_id]
    samples_root = (output_root or (REPO_ROOT / "samples")).resolve()
    sample_dir = samples_root / spec.slug
    brd_path = sample_dir / "BRD.md"
    if not brd_path.exists():
        raise FileNotFoundError(f"Sample BRD not found: {brd_path}")
    brd_text = brd_path.read_text(encoding="utf-8")

    orig_exec_mode = settings.AAISE_EXECUTION_MODE
    settings.AAISE_EXECUTION_MODE = execution_mode

    tmp_root = Path(tempfile.mkdtemp(prefix=f"aaise_demo_{sample_id}_"))
    db_path = tmp_root / "demo.db"
    workspace_root = tmp_root / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    session, engine = _create_isolated_session(db_path)

    litellm_rec = RecordingLLMGateway(gateway_override or LiteLLMAdapter())
    ollama_rec = RecordingLLMGateway(gateway_override or OllamaAdapter())
    resolver = LLMProviderResolver(litellm_adapter=litellm_rec, ollama_adapter=ollama_rec)
    git_service = GitService(db=session, base_workspace_dir=str(workspace_root))
    tracker = TokenTrackerService(db=session)

    try:
        project = ProjectORM(
            name=spec.project_name,
            target_framework=spec.target_framework,
        )
        session.add(project)
        session.flush()

        for agent_enum in AgentType:
            is_enabled = True
            if agent_enum == AgentType.MOCK_DEVELOPER:
                is_enabled = spec.enable_mock_vendor
            elif agent_enum == AgentType.QA_ENGINEER:
                is_enabled = spec.enable_qa
            elif agent_enum == AgentType.SECURITY_REVIEWER:
                is_enabled = spec.enable_security
            session.add(
                ProjectAgentConfigORM(
                    project_id=project.id,
                    agent_type=agent_enum.value,
                    is_enabled=is_enabled,
                    provider=provider,
                    model_name=model,
                )
            )
        session.commit()

        baseline_commit: str | None = None
        if spec.brownfield_source_slug:
            resolved_baseline = (
                baseline_dir
                if baseline_dir is not None
                else samples_root / spec.brownfield_source_slug / "generated" / "channel-app"
            )
            baseline_commit = _seed_brownfield_baseline(git_service, project.id, resolved_baseline)

        orchestrator = OrchestratorService(
            db=session,
            resolver=resolver,
            git_service=git_service,
            tracker=tracker,
        )

        approval_log: list[dict[str, Any]] = []
        state = await orchestrator.start_workflow(
            project_id=project.id,
            user_requirement=brd_text,
        )

        terminal_statuses = {"COMPLETED", "FAILED", "CANCELLED", "RELEASE_BLOCKED"}
        for _ in range(max_approval_steps):
            if state.get("is_completed"):
                break
            run_row = (
                session.query(WorkflowRunORM)
                .filter_by(project_id=project.id)
                .order_by(WorkflowRunORM.created_at.desc())
                .first()
            )
            if run_row and run_row.status in terminal_statuses:
                break

            pending = (
                session.query(HumanApprovalORM)
                .filter_by(status="PENDING")
                .order_by(HumanApprovalORM.requested_at.desc())
                .first()
            )
            if not pending:
                break

            orchestrator.approval_engine.resolve_approval(
                pending.id,
                approved=True,
                reviewer_comments=f"Auto-approved by P0-1 demo runner ({spec.slug}).",
            )
            session.commit()
            approval_log.append({
                "approval_id": str(pending.id),
                "gate_type": pending.gate_type,
                "decision": "APPROVED",
                "resolved_at": datetime.now(UTC).isoformat(),
            })
            state = await orchestrator.start_workflow(
                project_id=project.id,
                user_requirement="approved",
            )

        workspace_dir = Path(str(state.get("workspace_path") or workspace_root))
        default_channel = git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP)
        channel_repo = Path(str(state.get("channel_repo_path") or default_channel))
        default_mock = git_service.get_repository_path(project.id, RepositoryType.MOCK_VENDOR_API)
        mock_repo = (
            Path(str(state.get("mock_repo_path") or default_mock))
            if spec.enable_mock_vendor
            else None
        )

        generated_dir = sample_dir / "generated"
        evidence_dir = sample_dir / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)

        docs_exported = export_clean_tree(workspace_dir / "docs", generated_dir / "docs")
        channel_exported = export_clean_tree(channel_repo, generated_dir / "channel-app")
        mock_exported = (
            export_clean_tree(mock_repo, generated_dir / "mock-vendor-api")
            if mock_repo is not None
            else []
        )

        build_verified = bool(state.get("build_success", False))
        build_sections: list[str] = []
        if state.get("build_evidence"):
            build_sections.append("=== Platform Agent 3 Build Log ===")
            build_sections.append(redact_sensitive_text(state["build_evidence"]))

        if run_dotnet_verify and channel_exported:
            ok_channel, log_channel = run_independent_dotnet_verification(
                generated_dir / "channel-app"
            )
            build_sections.append("\n=== Independent Verification: channel-app ===")
            build_sections.append(redact_sensitive_text(log_channel))
            build_verified = ok_channel
            if mock_repo is not None and mock_exported:
                ok_mock, log_mock = run_independent_dotnet_verification(
                    generated_dir / "mock-vendor-api"
                )
                build_sections.append("\n=== Independent Verification: mock-vendor-api ===")
                build_sections.append(redact_sensitive_text(log_mock))
                build_verified = build_verified and ok_mock

        (evidence_dir / "build_and_test.log").write_text(
            "\n".join(build_sections).strip() + "\n",
            encoding="utf-8",
        )

        if baseline_commit:
            patch_diff = _capture_git_diff(channel_repo, baseline_commit)
            (evidence_dir / "brownfield_patch.diff").write_text(patch_diff, encoding="utf-8")

        all_transcript_entries = sorted(
            [*litellm_rec.entries, *ollama_rec.entries],
            key=lambda e: (e["timestamp_utc"], e["call_index"]),
        )
        for idx, entry in enumerate(all_transcript_entries, 1):
            entry["call_index"] = idx

        (evidence_dir / "llm_transcript.json").write_text(
            json.dumps(
                {
                    "sample_id": spec.sample_id,
                    "slug": spec.slug,
                    "provider": provider,
                    "model": model,
                    "captured_at_utc": datetime.now(UTC).isoformat(),
                    "calls": all_transcript_entries,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        qa_report = _collect_qa_report(session, project.id)
        security_report = _collect_security_report(session, project.id)
        (evidence_dir / "qa_report.json").write_text(
            json.dumps(qa_report, indent=2), encoding="utf-8"
        )
        (evidence_dir / "security_report.json").write_text(
            json.dumps(security_report, indent=2), encoding="utf-8"
        )

        manifest = (
            session.query(GitReleaseManifestORM)
            .filter_by(project_id=project.id)
            .order_by(GitReleaseManifestORM.created_at.desc())
            .first()
        )
        token_totals = _collect_token_totals(session)

        summary: dict[str, Any] = {
            "sample_id": spec.sample_id,
            "slug": spec.slug,
            "project_name": spec.project_name,
            "target_framework": spec.target_framework,
            "provider": provider,
            "model": model,
            "execution_mode": execution_mode,
            "captured_at_utc": datetime.now(UTC).isoformat(),
            "is_completed": bool(state.get("is_completed", False)),
            "final_phase": str(state.get("current_phase", "UNKNOWN")),
            "build_verified": build_verified,
            "qa_status": str(state.get("qa_status") or "NOT_RUN"),
            "security_status": str(state.get("security_status") or "NOT_RUN"),
            "channel_commit_hash": state.get("channel_commit_hash"),
            "mock_commit_hash": state.get("mock_commit_hash"),
            "baseline_commit_hash": baseline_commit,
            "release_manifest": (
                {
                    "release_tag": manifest.release_tag,
                    "channel_commit_hash": manifest.channel_commit_hash,
                    "mock_commit_hash": manifest.mock_commit_hash,
                    "build_status": manifest.build_status,
                    "qa_status": manifest.qa_status,
                    "security_status": manifest.security_status,
                }
                if manifest
                else None
            ),
            "approvals": approval_log,
            "llm_calls_recorded": len(all_transcript_entries),
            "token_totals": token_totals,
            "exported_files": {
                "docs": docs_exported,
                "channel_app": channel_exported,
                "mock_vendor_api": mock_exported,
            },
        }
        (evidence_dir / "workflow_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        (sample_dir / "README.md").write_text(
            _render_sample_readme(spec, provider, model, summary),
            encoding="utf-8",
        )
        return summary
    finally:
        settings.AAISE_EXECUTION_MODE = orig_exec_mode
        session.close()
        engine.dispose()
        shutil.rmtree(tmp_root, ignore_errors=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run reproducible AAISE end-to-end demo samples and capture P0-1 evidence."
    )
    parser.add_argument(
        "--sample",
        choices=["01", "02", "03", "all"],
        default="01",
        help="Which canonical sample BRD to execute (default: 01).",
    )
    parser.add_argument("--provider", default="gemini", help="LLM provider (default: gemini).")
    parser.add_argument(
        "--model",
        default="gemini-3.5-flash-lite",
        help="LLM model identifier (default: gemini-3.5-flash-lite).",
    )
    parser.add_argument(
        "--execution-mode",
        choices=["local", "docker"],
        default="local",
        help="Build/test execution mode (default: local).",
    )
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "samples"),
        help="Output directory containing sample folders (default: samples/).",
    )
    parser.add_argument(
        "--baseline-dir",
        default=None,
        help="Optional baseline channel-app directory for Sample 03 brownfield patch.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    targets = ["01", "02", "03"] if args.sample == "all" else [args.sample]
    output_root = Path(args.output_root)
    baseline_dir = Path(args.baseline_dir) if args.baseline_dir else None

    for sid in targets:
        summary = asyncio.run(
            run_sample(
                sid,
                provider=args.provider,
                model=args.model,
                execution_mode=args.execution_mode,
                output_root=output_root,
                baseline_dir=baseline_dir,
            )
        )
        print(
            json.dumps(
                {
                    "sample": summary["slug"],
                    "final_phase": summary["final_phase"],
                    "is_completed": summary["is_completed"],
                    "build_verified": summary["build_verified"],
                    "qa_status": summary["qa_status"],
                    "security_status": summary["security_status"],
                    "llm_calls": summary["llm_calls_recorded"],
                    "total_tokens": summary["token_totals"]["total_tokens"],
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
