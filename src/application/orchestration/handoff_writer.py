from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _derive_next_action(state: dict[str, Any]) -> str:
    if state.get("is_cancelled"):
        return "Workflow was cancelled. Review partial changes in Git and re-run from the desired phase."
    if state.get("is_completed"):
        return "Workflow completed. Review artifacts, run the application, or push verified branches to remote Git."

    phase = str(state.get("current_phase") or "SPECIFICATION").upper()
    if phase in ("SPECIFICATION", "SPEC_APPROVAL") and not state.get("spec_approved"):
        return "Review `docs/TECHNICAL_DESIGN.md` and test specs, then Approve & Continue or Request Changes."
    if phase in ("MOCK_DEVELOPMENT", "MOCK_APPROVAL") and not state.get("mock_approved"):
        return "Review `mock-vendor-api` endpoints, then Approve & Continue to Channel App coding."
    if phase in ("DEVELOPMENT", "CODE_APPROVAL"):
        if not state.get("build_success", True):
            return "Fix remaining build/compiler errors in `channel-app` (Agent 3) before running QA."
        if not state.get("code_approved"):
            return "Review `channel-app` Code Diff and build status, then Approve & Continue to QA."
    if phase in ("QA_VERIFICATION", "QA_APPROVAL", "DEFECT_REMEDIATION"):
        if str(state.get("qa_status", "")).startswith("FAILED") or int(state.get("qa_failed_count") or 0) > 0:
            return "Remediate the open QA defects listed below in `channel-app` (Agent 3) and re-run Agent 4 QA."
        return "Review QA Test Results and Approve & Continue to Security Audit."
    if phase in ("SECURITY_AUDIT", "SECURITY_APPROVAL"):
        if int(state.get("security_findings_count") or 0) > 0:
            return "Review Agent 5 security findings and remediate CRITICAL/HIGH items in `channel-app` before release."
        return "Approve Security Audit to promote Release Manifest."
    return f"Resume workflow from phase `{phase}`."


def write_project_handoff_docs(
    workspace_path: str | Path,
    state: dict[str, Any],
    project_name: str = "AAISE Project",
    step_summary: str | None = None,
    files_touched: list[str] | None = None,
) -> list[str]:
    docs_dir = Path(workspace_path) / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    phase = str(state.get("current_phase") or "SPECIFICATION")
    framework = str(state.get("target_framework") or "unspecified")
    solo_agent = state.get("solo_agent")
    mode = f"Modular ({solo_agent})" if solo_agent else "Unified Pipeline"

    qa_status = str(state.get("qa_status") or "PENDING")
    qa_passed = int(state.get("qa_passed_count") or 0)
    qa_failed = int(state.get("qa_failed_count") or 0)
    sec_status = str(state.get("security_status") or "PENDING")
    sec_findings = int(state.get("security_findings_count") or 0)
    build_ok = state.get("build_success")
    build_str = "PASSED" if build_ok is True else ("FAILED" if build_ok is False else "PENDING")

    status_md = "\n".join([
        f"# Project Status — {project_name}",
        "",
        "| Field | Value |",
        "| :--- | :--- |",
        f"| **Last Updated** | `{now_utc}` |",
        f"| **Execution Mode** | `{mode}` |",
        f"| **Current Phase** | `{phase}` |",
        f"| **Target Framework** | `{framework}` |",
        f"| **Build Status** | `{build_str}` |",
        f"| **QA Status** | `{qa_status}` (`{qa_passed}` passed, `{qa_failed}` failed) |",
        f"| **Security Status** | `{sec_status}` (`{sec_findings}` findings) |",
        f"| **Channel Commit** | `{state.get('channel_commit_hash') or 'N/A'}` |",
        f"| **Mock Commit** | `{state.get('mock_commit_hash') or 'N/A'}` |",
        f"| **Release Tag** | `{state.get('release_tag') or 'N/A'}` |",
        f"| **Completed** | `{bool(state.get('is_completed'))}` |",
        "",
        "## Approval Gates",
        "",
        "| Gate | Approved |",
        "| :--- | :---: |",
        f"| Specification | `{bool(state.get('spec_approved'))}` |",
        f"| Mock Vendor API | `{bool(state.get('mock_approved'))}` |",
        f"| Channel Code | `{bool(state.get('code_approved'))}` |",
        f"| QA Verification | `{bool(state.get('qa_approved'))}` |",
        f"| Security Audit | `{bool(state.get('security_approved'))}` |",
        f"| Release Promotion | `{bool(state.get('release_approved'))}` |",
        "",
    ])
    (docs_dir / "STATUS.md").write_text(status_md, encoding="utf-8")

    tracking_path = docs_dir / "TRACKING.md"
    if not tracking_path.exists():
        tracking_header = "\n".join([
            f"# Execution Tracking Log — {project_name}",
            "",
            "| Timestamp (UTC) | Mode | Phase | Build | QA | Security | Summary |",
            "| :--- | :--- | :--- | :---: | :--- | :--- | :--- |",
            "",
        ])
        tracking_path.write_text(tracking_header, encoding="utf-8")

    summary_clean = (step_summary or f"Reached phase {phase}").replace("\n", " ").replace("|", "/")[:160]
    touched_note = f" ({len(files_touched)} files)" if files_touched else ""
    tracking_row = (
        f"| `{now_utc}` | `{mode}` | `{phase}` | `{build_str}` | "
        f"`{qa_status}` ({qa_passed}/{qa_passed + qa_failed}) | "
        f"`{sec_status}` ({sec_findings}) | {summary_clean}{touched_note} |\n"
    )
    with tracking_path.open("a", encoding="utf-8") as fh:
        fh.write(tracking_row)

    next_action = _derive_next_action(state)
    defects = state.get("active_defects") or []
    defect_lines = []
    for idx, d in enumerate(defects[:10], 1):
        if isinstance(d, dict):
            key = d.get("test_key") or d.get("id") or f"DEF-{idx}"
            desc = str(d.get("details") or d.get("description") or d.get("endpoint") or "Defect recorded")[:180]
            defect_lines.append(f"{idx}. **`{key}`**: {desc}")
        else:
            defect_lines.append(f"{idx}. {str(d)[:180]}")

    handoff_lines = [
        f"# Session Handoff — {project_name}",
        "",
        f"- **Timestamp**: `{now_utc}`",
        f"- **Stopped At Phase**: `{phase}` (`{mode}`)",
        f"- **Workflow Run ID**: `{state.get('workflow_run_id') or 'N/A'}`",
        f"- **Workspace Path**: `{workspace_path}`",
        "",
        "## Next Required Action",
        "",
        f"> {next_action}",
        "",
        "## Open Defects / Findings",
        "",
    ]
    if defect_lines:
        handoff_lines.extend(defect_lines)
    else:
        handoff_lines.append("- None recorded in current state.")

    handoff_lines.extend([
        "",
        "## Resume Instructions (New Session)",
        "",
        "1. Read `docs/STATUS.md` for current gate approvals and commit hashes.",
        "2. Check `docs/TRACKING.md` for chronological history of prior runs.",
        "3. Continue from the **Next Required Action** above without rewriting already-verified files.",
        "",
    ])
    (docs_dir / "HANDOFF.md").write_text("\n".join(handoff_lines), encoding="utf-8")

    return ["docs/STATUS.md", "docs/TRACKING.md", "docs/HANDOFF.md"]
