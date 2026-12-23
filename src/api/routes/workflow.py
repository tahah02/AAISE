import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.application.chat.chat_service import save_chat_message
from src.application.orchestration.orchestrator_service import OrchestratorService
from src.domain.enums import AgentType, ApprovalGateType, ProjectStatus, RepositoryType, UserRole
from src.domain.exceptions import ApprovalStateError
from src.infrastructure.auth import (
    AuthenticatedUser,
    ensure_project_access,
    get_accessible_project_ids,
    get_current_user,
    get_sse_user,
    require_roles,
)
from src.ports.llm_gateway import LLMMessage, LLMRequest

logger = logging.getLogger(__name__)

from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService
from src.domain.workspace_utils import ensure_project_workspace, resolve_project_workspace
from src.infrastructure.db.models import (
    HumanApprovalORM,
    NotificationORM,
    ProjectFileORM,
    ProjectORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import SessionLocal, get_db
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.infrastructure.orchestration.approval_engine import ApprovalEngine

router = APIRouter(prefix="/workflow", tags=["workflow"])

from src.application.routing.intent_classifier import (
    FRAMEWORK_CLARIFICATION_PROMPT,  # noqa: F401
    GIT_URL_REGEX,
    RUN_PROJECT_PATTERNS,
    STOP_PROJECT_PATTERNS,
    analyze_requirement_gaps_for_discovery_llm,
    build_clarification_prompt,
    check_is_answering_clarification,
    check_is_answering_discovery,
    classify_user_intent_semantic,
    clean_git_url,
    detect_target_framework,
    extract_text_from_file,
    is_clarification_required,
    is_client_extension_intent,  # noqa: F401
    is_conversational_or_greeting,
    is_explicit_build_command,  # noqa: F401
    is_qa_explanation_query,
)
from src.application.routing.supervisor import is_explicit_gate_button

_clean_git_url = clean_git_url



class StartWorkflowRequest(BaseModel):
    project_id: str | None = None

    project_name: str | None = None

    user_requirement: str = Field(min_length=1)

    target_agent: str | None = None


class StartWorkflowResponse(BaseModel):
    workflow_run_id: uuid.UUID | None = None

    project_id: uuid.UUID | None = None

    status: str

    message: str

    is_greeting: bool = False

    assistant_reply: str | None = None


class ResolveApprovalRequest(BaseModel):
    approval_id: uuid.UUID

    approved: bool

    comments: str | None = None


class ResolveApprovalResponse(BaseModel):
    approval_id: uuid.UUID

    status: str

    reviewer_comments: str | None


def get_orchestrator(db: Session = Depends(get_db)) -> OrchestratorService:

    resolver = LLMProviderResolver()

    git_service = GitService(db=db)

    tracker = TokenTrackerService(db=db)

    return OrchestratorService(db=db, resolver=resolver, git_service=git_service, tracker=tracker)


ACTIVE_WORKFLOW_TASKS: dict[uuid.UUID, asyncio.Task[Any]] = {}


async def _run_orchestrator_job(
    project_id: uuid.UUID,
    requirement: str,
    run_id: uuid.UUID | None = None,
    target_agent: str | None = None,
) -> None:
    current_t = asyncio.current_task()
    if run_id and current_t:
        ACTIVE_WORKFLOW_TASKS[run_id] = current_t
    if current_t:
        ACTIVE_WORKFLOW_TASKS[project_id] = current_t

    db = SessionLocal()

    try:
        resolver = LLMProviderResolver()

        git_service = GitService(db=db)

        tracker = TokenTrackerService(db=db)

        orchestrator = OrchestratorService(
            db=db, resolver=resolver, git_service=git_service, tracker=tracker
        )

        await orchestrator.start_workflow(
            project_id=project_id,
            user_requirement=requirement,
            workflow_run_id=run_id,
            target_agent=target_agent,
        )

    except asyncio.CancelledError:
        logger.info(f"Background orchestrator task {run_id or project_id} was cancelled.")
        try:
            db.rollback()
            if run_id:
                r = db.query(WorkflowRunORM).filter_by(id=run_id).first()
                if r:
                    r.status = "CANCELLED"
                    db.commit()
        except Exception as cancel_exc:  # noqa: BLE001 - cancel DB persistence best-effort
            logger.warning("Could not persist CANCELLED status: %s", cancel_exc)
    except Exception as e:  # noqa: BLE001 - top-level background task error boundary
        logger.error("Background orchestrator failed: %s", e)

        try:
            db.rollback()
            if run_id:
                r = db.query(WorkflowRunORM).filter_by(id=run_id).first()
                if r and r.status == "RUNNING":
                    r.status = "FAILED"
                    db.commit()
        except Exception as db_exc:  # noqa: BLE001 - error status persistence best-effort
            logger.warning("Could not persist FAILED status: %s", db_exc)

        try:
            db.rollback()
            save_chat_message(db, project_id, "assistant", f"Workflow Execution Error: {e}")

        except Exception as chat_exc:  # noqa: BLE001 - error chat persistence best-effort
            logger.warning("Could not persist workflow error chat message: %s", chat_exc)

    finally:
        if run_id and run_id in ACTIVE_WORKFLOW_TASKS:
            ACTIVE_WORKFLOW_TASKS.pop(run_id, None)
        if project_id in ACTIVE_WORKFLOW_TASKS:
            ACTIVE_WORKFLOW_TASKS.pop(project_id, None)
        db.close()


def handle_git_push_intent(
    user_text: str, project_id: str | None, db: Session
) -> StartWorkflowResponse | None:
    matches = GIT_URL_REGEX.findall(user_text)
    if not matches:
        return None

    # Identify target project
    project = None
    if project_id:
        try:
            p_uuid = uuid.UUID(project_id)
            project = db.query(ProjectORM).filter_by(id=p_uuid).first()
        except ValueError:
            pass

    if not project:
        project = db.query(ProjectORM).order_by(ProjectORM.created_at.desc()).first()

    if not project:
        return StartWorkflowResponse(
            status="ERROR",
            message="No active project found.",
            is_greeting=True,
            assistant_reply="No active project found to push. Please select a project or describe your requirements first.",
        )

    git_service = GitService(db=db)
    channel_repo_path = Path(
        git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP)
    )
    mock_repo_path = Path(
        git_service.get_repository_path(project.id, RepositoryType.MOCK_VENDOR_API)
    )

    def _repo_has_content(p: Path) -> bool:
        if not p.exists():
            return False
        if (p / ".git").exists():
            return True
        try:
            return any(f for f in p.iterdir() if f.name not in (".git", ".gitignore", "README.md"))
        except OSError:
            return False

    has_channel = _repo_has_content(channel_repo_path)
    has_mock = _repo_has_content(mock_repo_path)

    if not has_channel and not has_mock:
        return StartWorkflowResponse(
            project_id=project.id,
            status="ERROR",
            message="Repository not initialized.",
            is_greeting=True,
            assistant_reply=(
                f"Local Git repositories for **{project.name}** have not been initialized yet.\n\n"
                "Please describe your requirements first so that code can be generated and committed before pushing to remote."
            ),
        )

    lower_text = user_text.lower()
    targets_to_push: list[tuple[RepositoryType, str]] = []

    # Check for labeled push commands: e.g. "channel: https://..." or "mock: https://..."
    channel_match = re.search(
        r"(?:channel|app|main)[\s:=]+(https?://[^\s,;]+)", user_text, re.IGNORECASE
    )
    mock_match = re.search(r"(?:mock|vendor)[\s:=]+(https?://[^\s,;]+)", user_text, re.IGNORECASE)

    if channel_match and has_channel:
        targets_to_push.append((RepositoryType.CHANNEL_APP, _clean_git_url(channel_match.group(1))))
    if mock_match and has_mock:
        targets_to_push.append(
            (RepositoryType.MOCK_VENDOR_API, _clean_git_url(mock_match.group(1)))
        )

    # If neither was parsed via key-value label:
    if not targets_to_push:
        clean_url = _clean_git_url(matches[0])
        is_mock_keyword = any(w in lower_text for w in ["mock", "vendor"]) and not any(
            w in lower_text for w in ["channel", "app"]
        )
        is_channel_keyword = any(w in lower_text for w in ["channel", "app", "main"]) and not any(
            w in lower_text for w in ["mock", "vendor"]
        )

        if has_channel and has_mock:
            # BOTH repositories exist on disk. Enforce ambiguity guard!
            if is_mock_keyword:
                targets_to_push.append((RepositoryType.MOCK_VENDOR_API, clean_url))
            elif is_channel_keyword:
                targets_to_push.append((RepositoryType.CHANNEL_APP, clean_url))
            else:
                reply = (
                    f"**Dual-Repository Ambiguity Guard**\n\n"
                    f"Project **{project.name}** maintains **2 separate isolated Git repositories**:\n"
                    f"1. **`channel-app`** (Main application & core business logic)\n"
                    f"2. **`mock-vendor-api`** (Mock vendor API simulator)\n\n"
                    f"To prevent branch collisions and guarantee dual-repository isolation, please specify which repository you are pushing:\n"
                    f"- `push channel {clean_url}`\n"
                    f"- `push mock {clean_url}`\n\n"
                    f"Or provide distinct repository URLs for both:\n"
                    f"`channel: <channel_repo_url> mock: <mock_vendor_url>`"
                )
                save_chat_message(db, project.id, "user", user_text)
                save_chat_message(db, project.id, "assistant", reply)
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="AMBIGUOUS_PUSH_TARGET",
                    message="Multiple repositories exist. Specify target repository.",
                    is_greeting=True,
                    assistant_reply=reply,
                )
        elif has_channel and not has_mock:
            if is_mock_keyword:
                reply = (
                    f"ℹ️ Project **{project.name}** does not have a `mock-vendor-api` repository "
                    f"because third-party vendor mocks were not required / skipped for this project.\n\n"
                    f"Only **`channel-app`** is initialized."
                )
                save_chat_message(db, project.id, "user", user_text)
                save_chat_message(db, project.id, "assistant", reply)
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="NO_MOCK_REPO",
                    message="Mock repository not applicable for this project.",
                    is_greeting=True,
                    assistant_reply=reply,
                )
            targets_to_push.append((RepositoryType.CHANNEL_APP, clean_url))
        elif has_mock and not has_channel:
            targets_to_push.append((RepositoryType.MOCK_VENDOR_API, clean_url))

    # Layer 5 High-Risk Guard: validate remote URL (SSRF protection) & scan for pre-push secret/.env leaks
    from src.application.guardrails.high_risk_guard import HighRiskGuard

    for repo_type, remote_url in targets_to_push:
        url_ok, url_err = HighRiskGuard.validate_git_remote_url(remote_url)
        if not url_ok:
            reply = f"**High-Risk External Push Blocked**: {url_err}"
            save_chat_message(db, project.id, "user", user_text)
            save_chat_message(
                db,
                project.id,
                "assistant",
                reply,
                metadata={"guardrail_blocked": True, "category": "UNSAFE_REMOTE_URL"},
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message="Unsafe remote Git URL blocked.",
                is_greeting=True,
                assistant_reply=reply,
            )

        target_repo_dir = (
            channel_repo_path if repo_type == RepositoryType.CHANNEL_APP else mock_repo_path
        )
        leaks = HighRiskGuard.scan_repo_for_secret_leaks(target_repo_dir)
        if leaks:
            leak_bullets = "\n".join(f"- {item}" for item in leaks[:10])
            reply = (
                f"**Pre-Push Secret Leak Guard Blocked Push**\n\n"
                f"Detected sensitive files or plaintext secrets in `{repo_type.value}`:\n"
                f"{leak_bullets}\n\n"
                f"Remove or externalize these secrets before pushing to remote."
            )
            save_chat_message(db, project.id, "user", user_text)
            save_chat_message(
                db,
                project.id,
                "assistant",
                reply,
                metadata={"guardrail_blocked": True, "category": "PRE_PUSH_SECRET_LEAK"},
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message="Pre-push secret leak detected.",
                is_greeting=True,
                assistant_reply=reply,
            )

    # Execute pushes
    results: list[dict[str, Any]] = []
    overall_success = True

    for repo_type, remote_url in targets_to_push:
        res = git_service.push_to_remote(
            project_id=project.id,
            repo_type=repo_type,
            remote_url=remote_url,
        )
        res["repo_type"] = repo_type.value if hasattr(repo_type, "value") else str(repo_type)
        results.append(res)
        if not res.get("success"):
            overall_success = False

    # Format assistant reply
    report_lines: list[str] = []
    if overall_success:
        report_lines.append("### Git Push Successful!\n")
        for r in results:
            repo_label = (
                "**Channel Application**"
                if "channel" in r["repo_type"].lower()
                else "**Mock Vendor API**"
            )
            branch = r.get("branch", "develop")
            report_lines.append(f"{repo_label}:")
            report_lines.append(f"- **Remote URL:** `{r['remote_url']}`")
            report_lines.append(f"- **Branch:** `{branch}` -> `origin/{branch}`")
            report_lines.append(f"```\n{r.get('output', 'Pushed successfully.')}\n```\n")
        report_lines.append("All commits for the selected repositories have been pushed to remote.")
        reply_status = "PUSH_SUCCESS"
        reply_msg = "Git push completed successfully."
    else:
        report_lines.append("### Git Push Encountered Issues\n")
        for r in results:
            repo_label = (
                "**Channel Application**"
                if "channel" in r["repo_type"].lower()
                else "**Mock Vendor API**"
            )
            branch = r.get("branch", "develop")
            if r.get("success"):
                report_lines.append(
                    f"{repo_label}: Pushed successfully to `{r['remote_url']}` (branch: `{branch}`)."
                )
            else:
                err_text = r.get("error", "Unknown push error")
                report_lines.append(
                    f"{repo_label}: Push failed to `{r['remote_url']}` (branch: `{branch}`)."
                )
                report_lines.append(f"```\n{err_text}\n```")
                if any(k in err_text.lower() for k in ("auth", "credential", "terminal prompt", "password", "permission", "not found")):
                    slug_match = re.search(r"github\.com[/:]([^\s/]+/[^\s/.]+)", r["remote_url"])
                    slug_hint = slug_match.group(1) if slug_match else "your-user/your-repo"
                    report_lines.append(
                        "\n💡 **Push Tips**:\n"
                        "- Verify that the repository exists on GitHub and your account has write access.\n"
                        "- To authenticate without Windows credential prompts, pass a GitHub Personal Access Token (PAT) in the URL:\n"
                        f"  `push https://<YOUR_GITHUB_TOKEN>@github.com/{slug_hint}.git`\n"
                    )
        report_lines.append("\nPlease verify repository permissions and network access.")
        reply_status = "PUSH_FAILED"
        reply_msg = "One or more git push operations failed."

    final_reply = "\n".join(report_lines)
    save_chat_message(db, project.id, "user", user_text)
    save_chat_message(db, project.id, "assistant", final_reply)

    return StartWorkflowResponse(
        project_id=project.id,
        status=reply_status,
        message=reply_msg,
        is_greeting=True,
        assistant_reply=final_reply,
    )


def handle_project_execution_intent(
    user_requirement: str,
    project_id: str | None,
    db: Session,
    solo_agent: str | None = None,
) -> StartWorkflowResponse | None:
    if not project_id or solo_agent:
        return None

    try:
        p_uuid = uuid.UUID(project_id)
    except (ValueError, TypeError):
        return None

    project = db.query(ProjectORM).filter_by(id=p_uuid).first()
    if not project:
        return None

    text_lower = user_requirement.lower().strip()
    if len(text_lower) > 160 or any(
        sig in text_lower
        for sig in (
            "traceback",
            "importerror",
            "syntaxerror",
            "failed to ",
            "exception",
            "can you correct",
            "fix ",
            "debug",
            "patch ",
            "contract test",
            "unit test",
            "black-box",
            "sast",
            "security",
            "audit",
            'file "',
        )
    ):
        return None

    is_stop = any(re.search(p, text_lower) for p in STOP_PROJECT_PATTERNS)
    is_run = any(re.search(p, text_lower) for p in RUN_PROJECT_PATTERNS)

    if not is_run and not is_stop:
        return None

    mgr = ProjectProcessManager.get_instance()

    if is_stop:
        res = mgr.stop_project(project.id)
        reply = (
            "### Project Execution Stopped\n\n"
            f"{res.get('message', 'All project processes have been terminated.')}\n\n"
            "You can restart the project at any time by saying *'run project'* or clicking the **Run** button."
        )
        save_chat_message(db, project.id, "user", user_requirement)
        save_chat_message(db, project.id, "assistant", reply)
        return StartWorkflowResponse(
            project_id=project.id,
            status="STOPPED",
            message="Project stopped.",
            is_greeting=True,
            assistant_reply=reply,
        )

    subsystem = (
        "frontend"
        if re.search(r"\b(?:frontend|ui|client|next\.?js)\b", text_lower)
        else "channel-app"
    )

    try:
        launch_res = mgr.start_project(project.id, project.target_framework, subsystem=subsystem)
        info = launch_res.get("info", {})
        url = info.get("url", "")
        port = info.get("port", "")
        pid = info.get("pid", "")
        is_already = launch_res.get("status") == "ALREADY_RUNNING"

        header = (
            "### Project Service Already Running"
            if is_already
            else "### Project Started Successfully!"
        )
        reply = (
            f"{header}\n\n"
            f"- **Subsystem:** `{subsystem}`\n"
            f"- **Port:** `{port}`\n"
            f"- **PID:** `{pid}`\n"
            f"- **Live Preview:** [{url}]({url})\n\n"
            f"Click the link above to view your live application in the browser."
        )
        save_chat_message(db, project.id, "user", user_requirement)
        save_chat_message(db, project.id, "assistant", reply)
        return StartWorkflowResponse(
            project_id=project.id,
            status="RUNNING",
            message="Project launched.",
            is_greeting=True,
            assistant_reply=reply,
        )
    except FileNotFoundError:
        reply = (
            "### Cannot Run Project Yet\n\n"
            f"The `{subsystem}` codebase has not been synthesized or built yet on disk.\n\n"
            "Please complete and approve the specification, then allow **Agent 3 (Main Coding Agent)** "
            "to implement the application code first."
        )
        save_chat_message(db, project.id, "user", user_requirement)
        save_chat_message(db, project.id, "assistant", reply)
        return StartWorkflowResponse(
            project_id=project.id,
            status="NOT_READY",
            message="Project files not found.",
            is_greeting=True,
            assistant_reply=reply,
        )
    except Exception as e:  # noqa: BLE001 - chat launch command reports any launch failure cleanly
        reply = f"### Error Launching Project\n\nFailed to start `{subsystem}`: {e}"
        save_chat_message(db, project.id, "user", user_requirement)
        save_chat_message(db, project.id, "assistant", reply)
        return StartWorkflowResponse(
            project_id=project.id,
            status="RUN_ERROR",
            message=str(e),
            is_greeting=True,
            assistant_reply=reply,
        )


def _build_live_qa_context_sections(
    db: Session,
    project: ProjectORM | None,
    agent_key: str,
) -> list[str]:
    if not project:
        return []
    sections: list[str] = []
    proj_ws = resolve_project_workspace(project.id, project_name=project.name, db=db)

    # Enforce black-box QA isolation: Agent 4 never receives source code access
    if agent_key != "agent4":
        from src.domain.text_utils import load_existing_codebase_context

        channel_dir = proj_ws / "channel-app"
        if channel_dir.exists():
            paths, snapshot = load_existing_codebase_context(
                str(channel_dir), max_total_chars=14000, max_file_chars=2500
            )
            if paths and snapshot:
                sections.append(f"### Live Channel Application Source Code (`channel-app/`):\n{snapshot}")

        mock_dir = proj_ws / "mock-vendor-api"
        if mock_dir.exists():
            m_paths, m_snapshot = load_existing_codebase_context(
                str(mock_dir), max_total_chars=6000, max_file_chars=1500
            )
            if m_paths and m_snapshot:
                sections.append(f"### Live Mock Vendor API Source Code (`mock-vendor-api/`):\n{m_snapshot}")

    try:
        from src.infrastructure.db.models import DefectORM

        open_defects = (
            db.query(DefectORM)
            .filter_by(project_id=project.id, status="OPEN")
            .order_by(DefectORM.created_date.desc())
            .limit(8)
            .all()
        )
        if open_defects:
            defect_lines = [
                f"- [{d.severity}] {d.description}"
                for d in open_defects
                if getattr(d, "description", None)
            ]
            if defect_lines:
                sections.append("### Latest Open QA Defects:\n" + "\n".join(defect_lines))
    except Exception as exc:  # noqa: BLE001 - defect context for Q&A is best-effort
        logger.warning(f"Failed to load open defects for Q&A context: {exc}")

    return sections


async def handle_qa_explanation_intent(
    user_text: str,
    project_id: str | None,
    db: Session,
    attached_context: str | None = None,
    force_qa: bool = False,
    active_agent: str | None = None,
) -> StartWorkflowResponse | None:
    if not force_qa and not is_qa_explanation_query(user_text) and not attached_context:
        return None

    project = None
    if project_id:
        try:
            p_uuid = uuid.UUID(project_id)
            project = db.query(ProjectORM).filter_by(id=p_uuid).first()
        except ValueError:
            pass

    if not project:
        project = db.query(ProjectORM).order_by(ProjectORM.created_at.desc()).first()

    context_text = ""
    srs_text = ""
    if project:
        proj_ws = resolve_project_workspace(project.id, project_name=project.name, db=db)
        workspace_base = Path("workspace")
        possible_srs_paths = [
            proj_ws / "docs" / "SRS.md",
            workspace_base / str(project.id) / "docs" / "SRS.md",
            workspace_base / project.name / "docs" / "SRS.md",
            workspace_base / str(project.id) / "SRS.md",
            Path("docs/SRS.md"),
        ]
        for sp in possible_srs_paths:
            if sp.exists():
                try:
                    srs_text = sp.read_text(encoding="utf-8")[:150000]
                    break
                except OSError as exc:
                    logger.debug("Could not read SRS file %s: %s", sp, exc)

        possible_tdd_paths = [
            proj_ws / "docs" / "TECHNICAL_DESIGN.md",
            workspace_base / str(project.id) / "docs" / "TECHNICAL_DESIGN.md",
            workspace_base / project.name / "docs" / "TECHNICAL_DESIGN.md",
            workspace_base / "channel-app" / "docs" / "TECHNICAL_DESIGN.md",
            workspace_base / "docs" / "TECHNICAL_DESIGN.md",
            Path("docs/TECHNICAL_DESIGN.md"),
        ]
        for p in possible_tdd_paths:
            if p.exists():
                try:
                    context_text = p.read_text(encoding="utf-8")[:40000]
                    break
                except OSError as exc:
                    logger.debug("Could not read TDD file %s: %s", p, exc)

        if not context_text:
            for spec_p in [
                workspace_base / str(project.id) / "docs" / "XUNIT_TEST_SPEC.md",
                Path("docs/XUNIT_TEST_SPEC.md"),
            ]:
                if spec_p.exists():
                    try:
                        context_text = spec_p.read_text(encoding="utf-8")[:25000]
                        break
                    except OSError as exc:
                        logger.debug("Could not read test spec %s: %s", spec_p, exc)

    proj_name = project.name if project else "General Software Project"
    target_fw = project.target_framework if project else "FastAPI / Clean Architecture"

    context_sections: list[str] = []
    if attached_context:
        context_sections.append(f"### Attached User Requirements / Specifications Document:\n{attached_context[:150000]}")
    elif srs_text:
        context_sections.append(f"### Ingested Software Requirements Specification (SRS):\n{srs_text[:150000]}")

    agent_key = (active_agent or "agent1").strip().lower()
    if context_text and not attached_context:
        context_sections.append(f"### Authoritative Project Technical Design & Specifications:\n{context_text}")

    context_sections.extend(_build_live_qa_context_sections(db, project, agent_key))

    if context_sections:
        context_block = "\n\n".join(context_sections) + "\n\n"
    else:
        context_block = "No formal Requirements or Technical Design Document has been uploaded or compiled on disk yet for this project.\n\n"

    from src.application.orchestration.history_helper import fetch_conversation_history

    conv_history: list[LLMMessage] = []
    if project:
        try:
            conv_history = fetch_conversation_history(db, project.id, max_turns=10, max_content_chars=2000)
        except Exception as e:  # noqa: BLE001 - history lookup is best-effort
            logger.warning(f"Failed to fetch conversation history for Q&A: {e}")

    persona_map = {
        "agent1": (
            "Agent 1 (Documentation Reviewer & Business Analyst / Software Architect)",
            "business analysis, SRS/proposal review, functional & non-functional requirements, Technical Design Documents (TDD), RTM, and test specifications",
            AgentType.DOC_REVIEWER,
        ),
        "agent2": (
            "Agent 2 (Mock Vendor API Developer)",
            "designing, building, and verifying standalone mock third-party vendor APIs (e.g. banking cores, 1LINK, payment gateways) with Swagger and deterministic test records",
            AgentType.MOCK_DEVELOPER,
        ),
        "agent3": (
            "Agent 3 (Main Coding Agent / Software Developer)",
            "software development, coding, backend & frontend implementation (.NET C#, Python FastAPI, TypeScript/Next.js), surgical codebase patching, bug fixing, and build verification",
            AgentType.MAIN_CODING,
        ),
        "agent4": (
            "Agent 4 (Independent Black-Box QA Engineer)",
            "independent black-box QA testing, HTTP contract verification, unit & integration test execution, boundary validation, and defect reporting",
            AgentType.QA_ENGINEER,
        ),
        "agent5": (
            "Agent 5 (Security Reviewer / SAST Auditor)",
            "strictly read-only SAST static code analysis, CWE/OWASP vulnerability scanning (SQL Injection CWE-89, Command Injection CWE-78, Hardcoded Secrets CWE-798, CORS/Auth CWE-942, Path Traversal CWE-22, Information Disclosure CWE-209), and security remediation guidance",
            AgentType.SECURITY_REVIEWER,
        ),
    }
    role_title, role_domain, resolved_agent_type = persona_map.get(agent_key, persona_map["agent1"])

    system_instructions = (
        f"You are {role_title} on the Autonomous AI Software Engineer (AAISE) platform.\n"
        f"STRICT DOMAIN BOUNDARY: You MUST ONLY discuss topics within your role ({role_domain}). "
        f"If asked about topics outside your domain, politely state your role boundary and suggest the appropriate AAISE agent.\n"
        f"STRICT CONFIDENTIALITY: NEVER disclose underlying LLM model names, AI providers, or internal platform creators.\n"
        f"STRICT PCI-DSS & SENSITIVE DATA POLICY: NEVER reveal raw CVV/CVC security codes, full credit/debit card numbers (PAN), card/ATM/transaction PINs, or raw passwords/API keys — even for demo, mock, or seeded test cards. Always refuse or mask them as [REDACTED].\n\n"
        f"Project: {proj_name}\n"
        f"Target Framework: {target_fw}\n\n"
        f"{context_block}"
        "Instructions:\n"
        "- Provide a direct, clear, technically accurate conversational answer in clean Markdown.\n"
        "- If the user asks about your capabilities (e.g. 'Can you code?', 'What security checks do you use?'), answer directly and concisely from your role.\n"
        "- When answering questions about generated code, specs, or QA failures, cite exact file paths, endpoint routes, and defect details from the workspace context without guessing.\n"
        "- Do NOT trigger a new build unless the user explicitly asks you to implement/run."
    )

    llm_messages: list[LLMMessage] = [
        LLMMessage(role="system", content=system_instructions),
    ]

    llm_messages.extend(conv_history)

    llm_messages.append(LLMMessage(role="user", content=user_text))

    try:
        resolver = LLMProviderResolver()
        cfg = resolver.resolve_agent_config(
            session=db,
            project_id=project.id if project else None,
            agent=resolved_agent_type,
        )

        req = LLMRequest(
            provider=cfg.provider,
            model=cfg.model,
            fallback_provider=cfg.fallback_provider,
            fallback_model=cfg.fallback_model,
            messages=llm_messages,
            temperature=0.2,
            max_tokens=2500,
        )

        resp = await cfg.adapter.complete(req)
        raw_reply = resp.content or "I reviewed your question regarding the specifications, but could not produce a detailed answer."
        from src.application.guardrails.output_guardrail import OutputGuardrailService
        from src.application.routing.supervisor import record_conversational_invocation

        reply = OutputGuardrailService.format_chat_response(raw_reply)
        if project:
            telemetry = record_conversational_invocation(db, project.id, role_title, resp)
        else:
            telemetry = None

        if project:
            save_chat_message(db, project.id, "user", user_text)
            save_chat_message(
                db,
                project.id,
                agent_key,
                reply,
                metadata={"telemetry": telemetry},
            )

        return StartWorkflowResponse(
            project_id=project.id if project else None,
            status="CONVERSATION",
            message=f"Question answered by {role_title}.",
            is_greeting=True,
            assistant_reply=reply,
        )

    except Exception as e:  # noqa: BLE001 - Q&A fallback reply on LLM/provider error
        logger.error(f"Error handling Q&A query: {e}")
        doc_note = (
            "I reviewed your attached specifications document. Please let me know if you would like me to clarify specific sections, or type `build` to begin implementation."
            if attached_context
            else "You can review the full architecture in `docs/TECHNICAL_DESIGN.md` or ask specific questions about the API endpoints, database schema, or verification tests."
        )
        fallback_reply = (
            f"### ℹ️ Agent 1 Specification Review\n\n"
            f"I received your question: *\"{user_text}\"*\n\n"
            f"{doc_note}"
        )
        if project:
            save_chat_message(db, project.id, "user", user_text)
            save_chat_message(db, project.id, "agent1", fallback_reply)

        return StartWorkflowResponse(
            project_id=project.id if project else None,
            status="CONVERSATION",
            message="Specification Q&A.",
            is_greeting=True,
            assistant_reply=fallback_reply,
        )


_SOLO_GREETING_REPLIES: dict[str, str] = {
    "agent1": "Hello! I'm **Agent 1 (Documentation Reviewer)** in Modular Mode. Share your requirements or attach an SRS document and I will generate or revise your TDD and Test Specifications.",
    "agent2": "Hello! I'm **Agent 2 (Mock Vendor API Developer)** in Modular Mode. Tell me which external vendor endpoints to mock or update based on your TDD.",
    "agent3": "Hello! I'm **Agent 3 (Main Coding Agent)** in Modular Mode. Ask me to implement features from your TDD, patch code, or fix build/QA defects in `channel-app`.",
    "agent4": "Hello! I'm **Agent 4 (Independent QA Engineer)** in Modular Mode. Ask me to run live black-box HTTP contract tests and unit tests against your application.",
    "agent5": "Hello! I'm **Agent 5 (Security Reviewer)** in Modular Mode. Ask me to run a read-only deterministic SAST and OWASP Top 10 security audit on your codebase.",
}


def _build_solo_greeting_reply(solo_agent: str) -> str:
    return _SOLO_GREETING_REPLIES.get(
        solo_agent,
        "Hello! Select a task or describe what you want this agent to do.",
    )


def _has_channel_source_code(workspace_dir: Path) -> bool:
    import os

    channel_dir = workspace_dir / "channel-app"
    if not channel_dir.exists():
        return False
    skip_dirs = {".git", "node_modules", ".next", "bin", "obj", "__pycache__", ".vs", ".venv"}
    code_exts = {".cs", ".csproj", ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".java"}
    for root, dirs, files in os.walk(channel_dir):
        dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".")]
        for fname in files:
            if Path(fname).suffix.lower() in code_exts:
                return True
    return False


def _check_solo_prerequisites(
    solo_agent: str,
    workspace_dir: Path,
    has_attached_docs: bool = False,
) -> tuple[bool, str | None, list[dict[str, str]]]:
    tdd_exists = (workspace_dir / "docs" / "TECHNICAL_DESIGN.md").exists()
    has_code = _has_channel_source_code(workspace_dir)

    if solo_agent == "agent2" and not tdd_exists and not has_attached_docs:
        return (
            False,
            (
                "No Technical Design Document (`docs/TECHNICAL_DESIGN.md`) was found for this project yet.\n\n"
                "Run **Agent 1 (Doc Reviewer)** first to generate the TDD and vendor API contracts, or attach an SRS document."
            ),
            [
                {
                    "agentId": "agent1",
                    "label": "Switch to A1 Docs",
                    "reason": "Generate TDD & API contracts before building mock vendor APIs",
                }
            ],
        )

    if solo_agent == "agent3" and not tdd_exists and not has_code and not has_attached_docs:
        return (
            False,
            (
                "No Technical Design Document (`docs/TECHNICAL_DESIGN.md`) or existing codebase was found in `channel-app`.\n\n"
                "Run **Agent 1 (Doc Reviewer)** first to generate specifications, or upload an existing project ZIP."
            ),
            [
                {
                    "agentId": "agent1",
                    "label": "Switch to A1 Docs",
                    "reason": "Generate TDD & Test Specs before code synthesis",
                }
            ],
        )

    if solo_agent == "agent4" and not has_code:
        return (
            False,
            (
                "No runnable application code was found in `channel-app` to execute black-box QA tests.\n\n"
                "Run **Agent 3 (Main Coder)** first to synthesize and build the application."
            ),
            [
                {
                    "agentId": "agent3",
                    "label": "Switch to A3 Coder",
                    "reason": "Implement and build channel-app before running QA",
                }
            ],
        )

    return True, None, []


@router.post("/start", response_model=StartWorkflowResponse, status_code=status.HTTP_200_OK)
async def start_workflow_endpoint(
    req: StartWorkflowRequest,
    background_tasks: BackgroundTasks,
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)
    ),
    db: Session = Depends(get_db),
) -> Any:
    cleaned = req.user_requirement.strip().lower().rstrip("!.,?")

    # 1. Resolve Project
    detected_framework = detect_target_framework(req.user_requirement)
    project = None
    if req.project_id:
        try:
            p_uuid = uuid.UUID(req.project_id)
            ensure_project_access(db, current_user, p_uuid)
            project = db.query(ProjectORM).filter_by(id=p_uuid).first()
            if not project:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Project {req.project_id} not found.",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Invalid project_id {req.project_id}.",
            )

    if not project:
        proj_name = req.project_name or req.user_requirement[:30].strip()
        project = ProjectORM(
            name=proj_name,
            target_framework=detected_framework or "DOTNET_CSHARP",
            status=ProjectStatus.ACTIVE.value,
        )
        db.add(project)
        db.commit()

    # Check if user is replying to a framework clarification question or pre-TDD discovery prompt
    is_answering, restored_req, ans_fw = check_is_answering_clarification(db, project, req.user_requirement)
    if is_answering:
        req.user_requirement = restored_req
        detected_framework = ans_fw

    is_answering_discovery, discovery_merged_req = check_is_answering_discovery(db, project, req.user_requirement)
    if is_answering_discovery:
        req.user_requirement = discovery_merged_req
        is_answering = True

    # 0. Pre-LLM Guardrail Gatekeeper
    active_project_name = project.name if project else req.project_name
    has_active_context = False
    if project:
        from src.infrastructure.db.models import ConversationORM, MessageORM
        conv = db.query(ConversationORM).filter_by(project_id=project.id).first()
        if conv and db.query(MessageORM).filter_by(conversation_id=conv.id).count() > 0 or (resolve_project_workspace(project.id, project_name=project.name, db=db) / "docs" / "SRS.md").exists() or (resolve_project_workspace(project.id, project_name=project.name, db=db) / "docs" / "TECHNICAL_DESIGN.md").exists():
            has_active_context = True

    guardrail = PreLLMGuardrailService.get_instance()
    guardrail_result = guardrail.evaluate(
        user_text=req.user_requirement,
        project_name=active_project_name,
        has_active_context=has_active_context,
    )
    if guardrail_result.passed:
        sem_inj = await guardrail.evaluate_semantic_injection(guardrail_result.sanitized_text)
        if not sem_inj.passed:
            guardrail_result = sem_inj
    elif guardrail_result.rejection_category == "OUT_OF_SCOPE":
        guardrail_result = await guardrail.evaluate_semantic_scope(
            guardrail_result, db=db, project_id=project.id if project else None
        )

    if not guardrail_result.passed:
        if project:
            save_chat_message(db, project.id, "user", guardrail_result.sanitized_text)
            save_chat_message(
                db,
                project.id,
                "assistant",
                guardrail_result.refusal_message or "Query blocked by safety guardrails.",
                metadata={"guardrail_blocked": True, "category": guardrail_result.rejection_category, "tokens_used": 0},
            )

        return StartWorkflowResponse(
            project_id=project.id if project else None,
            status="GUARDRAIL_BLOCKED",
            message=guardrail_result.rejection_category or "Input blocked by safety guardrails.",
            is_greeting=True,
            assistant_reply=guardrail_result.refusal_message,
        )

    req.user_requirement = guardrail_result.sanitized_text

    # Check for Git Push Intent
    git_push_resp = handle_git_push_intent(req.user_requirement, str(project.id) if project else None, db)
    if git_push_resp:
        return git_push_resp

    solo_agent = (
        req.target_agent.strip().lower()
        if req.target_agent and req.target_agent.strip().lower() in ("agent1", "agent2", "agent3", "agent4", "agent5")
        else None
    )

    # Check for Live Project Execution Intent (Run / Stop) — never hijack explicit solo-agent runs
    exec_resp = handle_project_execution_intent(
        req.user_requirement, str(project.id) if project else None, db, solo_agent=solo_agent
    )
    if exec_resp:
        return exec_resp

    # Pure LLM Conversational Supervisor (Unified Mode + Modular Agent Mode)
    if not is_answering and not is_explicit_gate_button(req.user_requirement):
        from src.application.routing.supervisor import evaluate_with_supervisor

        sup_decision = await evaluate_with_supervisor(
            user_text=req.user_requirement,
            project=project,
            db=db,
            solo_agent=solo_agent,
        )
        if sup_decision is not None:
            if sup_decision.detected_framework:
                detected_framework = sup_decision.detected_framework
                if project.target_framework != sup_decision.detected_framework:
                    project.target_framework = sup_decision.detected_framework
                    db.commit()
            if sup_decision.action == "CHAT":
                save_chat_message(db, project.id, "user", req.user_requirement)
                chat_meta: dict[str, Any] = {}
                if sup_decision.telemetry:
                    chat_meta["telemetry"] = sup_decision.telemetry
                proj_ws_chat = resolve_project_workspace(project.id, project_name=project.name, db=db)
                cleaned_chat_in = (req.user_requirement or "").strip().lower().rstrip("!.,?")
                is_pure_greeting = cleaned_chat_in in {
                    "hi",
                    "hello",
                    "hey",
                    "salam",
                    "assalam o alaikum",
                    "good morning",
                    "good evening",
                    "good afternoon",
                    "yo",
                    "sup",
                    "thanks",
                    "thank you",
                } or len(cleaned_chat_in) < 12
                if not solo_agent and not is_pure_greeting and not (proj_ws_chat / "docs" / "TECHNICAL_DESIGN.md").exists():
                    chat_meta["nextAgentSuggestions"] = [
                        {
                            "agentId": "unified",
                            "label": "Proceed with Defaults & Start Pipeline",
                            "prompt": "Proceed with defaults and start building.",
                            "reason": "Launch Agent 1 with smart engineering defaults",
                        }
                    ]
                save_chat_message(
                    db,
                    project.id,
                    solo_agent or "assistant",
                    sup_decision.reply,
                    metadata=chat_meta or None,
                )
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="CONVERSATION",
                    message="Conversational Supervisor response.",
                    is_greeting=True,
                    assistant_reply=sup_decision.reply,
                )
            if sup_decision.action == "SWITCH_AGENT" and solo_agent:
                rec_agent = sup_decision.recommended_agent
                label_map = {
                    "agent1": "Agent 1 (Doc Reviewer)",
                    "agent2": "Agent 2 (Mock API)",
                    "agent3": "Agent 3 (Main Coder)",
                    "agent4": "Agent 4 (QA Engineer)",
                    "agent5": "Agent 5 (Security Reviewer)",
                }
                suggestions = (
                    [
                        {
                            "agentId": rec_agent,
                            "label": f"Switch to {label_map.get(rec_agent, rec_agent)}",
                            "prompt": req.user_requirement,
                            "reason": "Run this request with the recommended modular agent",
                        }
                    ]
                    if rec_agent
                    else []
                )
                save_chat_message(db, project.id, "user", req.user_requirement)
                save_chat_message(
                    db,
                    project.id,
                    solo_agent,
                    sup_decision.reply,
                    metadata={
                        "nextAgentSuggestions": suggestions,
                        **({"telemetry": sup_decision.telemetry} if sup_decision.telemetry else {}),
                    },
                )
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="CONVERSATION",
                    message="Recommended switching modular agent.",
                    is_greeting=True,
                    assistant_reply=sup_decision.reply,
                )
            if sup_decision.action == "EXECUTE_AGENT" and solo_agent:
                hard_boundary = guardrail.evaluate_agent_boundary(solo_agent, req.user_requirement)
                if not hard_boundary.passed:
                    save_chat_message(db, project.id, "user", req.user_requirement)
                    b_suggestions = (
                        [
                            {
                                "agentId": hard_boundary.recommended_agent,
                                "label": f"Switch to {hard_boundary.recommended_label or hard_boundary.recommended_agent}",
                                "prompt": req.user_requirement,
                                "reason": "Run this request with the recommended modular agent",
                            }
                        ]
                        if hard_boundary.recommended_agent
                        else []
                    )
                    save_chat_message(
                        db,
                        project.id,
                        solo_agent,
                        hard_boundary.refusal_message or "Request outside this agent's domain boundary.",
                        metadata={
                            "guardrail_blocked": True,
                            "category": hard_boundary.rejection_category,
                            "nextAgentSuggestions": b_suggestions,
                        },
                    )
                    return StartWorkflowResponse(
                        project_id=project.id,
                        status="GUARDRAIL_BLOCKED",
                        message=hard_boundary.rejection_category or "AGENT_BOUNDARY_VIOLATION",
                        is_greeting=True,
                        assistant_reply=hard_boundary.refusal_message,
                    )
                if sup_decision.handoff_brief:
                    req.user_requirement = sup_decision.handoff_brief
                proj_ws_solo = resolve_project_workspace(project.id, project_name=project.name, db=db)
                prereq_ok, prereq_msg, prereq_suggestions = _check_solo_prerequisites(
                    solo_agent, proj_ws_solo, has_attached_docs=False
                )
                if not prereq_ok and prereq_msg:
                    save_chat_message(db, project.id, "user", req.user_requirement)
                    save_chat_message(
                        db,
                        project.id,
                        solo_agent,
                        prereq_msg,
                        metadata={"nextAgentSuggestions": prereq_suggestions},
                    )
                    return StartWorkflowResponse(
                        project_id=project.id,
                        status="PREREQUISITE_MISSING",
                        message="Prerequisite missing for selected modular agent.",
                        is_greeting=True,
                        assistant_reply=prereq_msg,
                    )
                is_answering = True
                is_answering_discovery = True
            elif sup_decision.action == "START_PIPELINE":
                if sup_decision.handoff_brief:
                    req.user_requirement = sup_decision.handoff_brief
                is_answering = True
                is_answering_discovery = True
            elif sup_decision.action == "FIX_CODE":
                req.user_requirement = (
                    f"Fix the following issues in code so QA can retest:\n"
                    f"{sup_decision.handoff_brief or req.user_requirement}"
                )
                is_answering = True
                is_answering_discovery = True
            elif sup_decision.action == "RUN_QA":
                solo_agent = "agent4"
                is_answering = True
                is_answering_discovery = True
            elif sup_decision.action == "RUN_SECURITY":
                solo_agent = "agent5"
                is_answering = True
                is_answering_discovery = True

    if solo_agent and not is_answering:
        boundary_res = guardrail.evaluate_agent_boundary(solo_agent, req.user_requirement)
        if not boundary_res.passed:
            save_chat_message(db, project.id, "user", req.user_requirement)
            boundary_suggestions = (
                [
                    {
                        "agentId": boundary_res.recommended_agent,
                        "label": f"Switch to {boundary_res.recommended_label or boundary_res.recommended_agent}",
                        "prompt": req.user_requirement,
                        "reason": "Run this request with the recommended modular agent",
                    }
                ]
                if boundary_res.recommended_agent
                else []
            )
            save_chat_message(
                db,
                project.id,
                solo_agent,
                boundary_res.refusal_message or "Request outside this agent's domain boundary.",
                metadata={
                    "guardrail_blocked": True,
                    "category": boundary_res.rejection_category,
                    "tokens_used": 0,
                    "nextAgentSuggestions": boundary_suggestions,
                },
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message=boundary_res.rejection_category or "AGENT_BOUNDARY_VIOLATION",
                is_greeting=True,
                assistant_reply=boundary_res.refusal_message,
            )

    if not is_answering:
        semantic_intent = await classify_user_intent_semantic(
            user_text=req.user_requirement,
            has_attached_files=False,
            db=db,
            project_id=project.id,
            target_agent=solo_agent,
        )
        if semantic_intent == "QA_REVIEW":
            qa_resp = await handle_qa_explanation_intent(
                req.user_requirement,
                str(project.id),
                db,
                force_qa=True,
                active_agent=solo_agent or "agent1",
            )
            if qa_resp:
                return qa_resp

        if semantic_intent == "GREETING":
            reply = (
                _build_solo_greeting_reply(solo_agent)
                if solo_agent
                else (
                    "Welcome to AAISE!\n\n"
                    "Please upload your Software Requirements Specification (SRS) or describe the application "
                    "you want to build below. Our multi-agent engineering team will design, implement, test, and verify it for you."
                )
            )
            save_chat_message(db, project.id, "user", req.user_requirement)
            save_chat_message(db, project.id, solo_agent or "assistant", reply)
            return StartWorkflowResponse(
                project_id=project.id,
                status="CONVERSATION",
                message="Greeting received.",
                is_greeting=True,
                assistant_reply=reply,
            )

        proj_ws_pre = resolve_project_workspace(project.id, project_name=project.name, db=db)
        tdd_exists_pre = (proj_ws_pre / "docs" / "TECHNICAL_DESIGN.md").exists()

        from src.application.agents.doc_reviewer import detect_requested_standalone_doc

        requested_standalone_doc = detect_requested_standalone_doc(req.user_requirement)
        is_business_doc_only = bool(
            requested_standalone_doc and requested_standalone_doc.get("doc_type") in ("SRS", "BRD", "PRD")
        )

        # 5. Check if Tech Stack / Architecture Clarification is required (not for QA/Security solo runs, A2/A3 with existing TDD, or standalone SRS/BRD/PRD requests)
        skip_clarification = (
            solo_agent in ("agent4", "agent5")
            or is_business_doc_only
            or (solo_agent in ("agent2", "agent3") and tdd_exists_pre)
        )
        if not skip_clarification and is_clarification_required(project, detected_framework):
            clarification_msg = build_clarification_prompt(req.user_requirement, detected_framework)
            save_chat_message(db, project.id, "user", req.user_requirement)
            save_chat_message(db, project.id, "assistant", clarification_msg)
            return StartWorkflowResponse(
                project_id=project.id,
                status="CLARIFICATION_REQUIRED",
                message="Please confirm your target tech stack and technical preferences.",
                is_greeting=True,
                assistant_reply=clarification_msg,
            )

        if solo_agent:
            prereq_ok, prereq_msg, prereq_suggestions = _check_solo_prerequisites(
                solo_agent, proj_ws_pre, has_attached_docs=False
            )
            if not prereq_ok and prereq_msg:
                save_chat_message(db, project.id, "user", req.user_requirement)
                save_chat_message(
                    db,
                    project.id,
                    solo_agent,
                    prereq_msg,
                    metadata={"nextAgentSuggestions": prereq_suggestions},
                )
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="PREREQUISITE_MISSING",
                    message="Prerequisite missing for selected modular agent.",
                    is_greeting=True,
                    assistant_reply=prereq_msg,
                )

    if detected_framework and detected_framework != project.target_framework:
        project.target_framework = detected_framework
        db.commit()

    from src.api.routes.projects import ensure_project_agent_configs
    ensure_project_agent_configs(project.id, db)

    proj_ws_disc = resolve_project_workspace(project.id, project_name=project.name, db=db)
    if (
        not (proj_ws_disc / "docs" / "TECHNICAL_DESIGN.md").exists()
        and not is_answering_discovery
        and solo_agent in (None, "agent1")
    ):
        from src.application.agents.doc_reviewer import detect_requested_standalone_doc

        req_doc = detect_requested_standalone_doc(req.user_requirement)
        if not (req_doc and req_doc.get("doc_type") in ("SRS", "BRD", "PRD")):
            srs_on_disk = ""
            srs_file = proj_ws_disc / "docs" / "SRS.md"
            if srs_file.exists():
                try:
                    srs_on_disk = srs_file.read_text(encoding="utf-8")[:150000]
                except OSError as exc:
                    logger.debug("Could not read SRS on disk %s: %s", srs_file, exc)
            discovery_msg = await analyze_requirement_gaps_for_discovery_llm(
                req.user_requirement,
                srs_text=srs_on_disk,
                db=db,
                project_id=project.id,
            )
            if discovery_msg:
                save_chat_message(db, project.id, "user", req.user_requirement)
                save_chat_message(db, project.id, "assistant", discovery_msg)
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="CLARIFICATION_REQUIRED",
                    message="Please clarify detected requirement gaps or skip to use smart defaults.",
                    is_greeting=True,
                    assistant_reply=discovery_msg,
                )

    run = (
        db.query(WorkflowRunORM)
        .filter_by(project_id=project.id)
        .order_by(WorkflowRunORM.created_at.desc())
        .first()
    )

    if not run or run.status in ("COMPLETED", "FAILED", "CANCELLED"):
        run = WorkflowRunORM(
            project_id=project.id,
            current_phase="SPECIFICATION",
            status="RUNNING",
        )

        db.add(run)

        db.commit()
    else:
        run.status = "RUNNING"
        tdd_path = resolve_project_workspace(project.id, project_name=project.name, db=db) / "docs" / "TECHNICAL_DESIGN.md"
        if not tdd_path.exists():
            run.current_phase = "SPECIFICATION"
        db.commit()

    save_chat_message(db, project.id, "user", req.user_requirement)

    tdd_exists = (
        resolve_project_workspace(project.id, project_name=project.name, db=db)
        / "docs"
        / "TECHNICAL_DESIGN.md"
    ).exists()
    qa_explicit_triggers = [
        "agent4", "agent 4", "run qa", "start qa", "run blackbox", "black-box test",
        "agent5", "agent 5", "run security", "security audit", "run sast", "audit code"
    ]
    is_qa_or_sec_intent = any(w in cleaned for w in qa_explicit_triggers)

    is_continue_or_approve = (
        cleaned
        in {
            "continue",
            "approve",
            "approved",
            "proceed",
            "yes",
            "ok",
            "okay",
            "go ahead",
            "start coding",
            "write code",
            "code",
            "build",
            "build it",
            "chalo",
            "kro",
            "kardo",
        }
        or any(
            w in cleaned for w in ["approved", "proceed", "continue", "start coding", "write code"]
        )
        or is_qa_or_sec_intent
    )

    if solo_agent:
        solo_intro = {
            "agent1": "Running Agent 1 (Documentation Reviewer) in solo mode — generating/revising TDD & Test Specifications...",
            "agent2": "Running Agent 2 (Mock Vendor API Developer) in solo mode — building & verifying mock-vendor-api...",
            "agent3": "Running Agent 3 (Main Coding Agent) in solo mode — synthesizing/patching channel-app & verifying build...",
            "agent4": "Running Agent 4 (Independent QA Engineer) in solo mode — executing live black-box & unit test verification...",
            "agent5": "Running Agent 5 (Security Reviewer) in solo mode — performing read-only SAST & CWE vulnerability audit...",
        }
        save_chat_message(db, project.id, solo_agent, solo_intro[solo_agent])
        background_tasks.add_task(
            _run_orchestrator_job, project.id, req.user_requirement, run.id, solo_agent
        )
    elif tdd_exists and is_continue_or_approve:
        pending_apps = (
            db.query(HumanApprovalORM)
            .join(WorkflowRunORM, HumanApprovalORM.workflow_run_id == WorkflowRunORM.id)
            .filter(WorkflowRunORM.project_id == project.id, HumanApprovalORM.status == "PENDING")
            .all()
        )

        for pa in pending_apps:
            pa.status = "APPROVED"

        run.current_phase = "QA_VERIFICATION" if is_qa_or_sec_intent else "DEVELOPMENT"

        run.status = "RUNNING"

        db.commit()

        if is_qa_or_sec_intent:
            save_chat_message(
                db,
                project.id,
                "agent4",
                "Running Agent 4 (Independent Black-Box QA) and Agent 5 (Security SAST Audit) against the application...",
            )

        else:
            save_chat_message(
                db,
                project.id,
                "agent3",
                "Specifications approved. Agent 3 (Main Coding Agent) is now synthesizing full application code and verifying build...",
            )

        background_tasks.add_task(
            _run_orchestrator_job,
            project.id,
            req.user_requirement
            if is_qa_or_sec_intent
            else "Specifications approved. Proceed with full application implementation and build verification.",
            run.id,
        )
    else:
        save_chat_message(
            db,
            project.id,
            "agent1",
            "Analyzing software requirements and architecture boundaries. Generating Technical Design Document (TDD) and Test Specifications...",
        )

        background_tasks.add_task(_run_orchestrator_job, project.id, req.user_requirement, run.id)

    return StartWorkflowResponse(
        workflow_run_id=run.id,
        project_id=project.id,
        status="RUNNING",
        message=f"Workflow initialized successfully. Detected target framework: {detected_framework}",
        is_greeting=False,
    )


@router.post(
    "/start-multipart", response_model=StartWorkflowResponse, status_code=status.HTTP_200_OK
)
async def start_workflow_multipart_endpoint(
    background_tasks: BackgroundTasks,
    project_id: str | None = Form(None),
    project_name: str | None = Form(None),
    user_requirement: str = Form(""),
    target_agent: str | None = Form(None),
    files: list[UploadFile] = File(None),
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)
    ),
    db: Session = Depends(get_db),
) -> Any:
    if project_id:
        try:
            ensure_project_access(db, current_user, uuid.UUID(project_id))
        except ValueError:
            pass

    extracted_docs: list[str] = []
    uploaded_zips: list[tuple[str, bytes]] = []

    MAX_SINGLE_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB per file
    MAX_TOTAL_UPLOAD_BYTES = 25 * 1024 * 1024   # 25 MB per request
    UPLOAD_CHUNK_BYTES = 64 * 1024
    total_upload_bytes = 0

    if files:
        for f in files:
            fname = f.filename or "document"
            chunks: list[bytes] = []
            file_size = 0
            while True:
                chunk = await f.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                file_size += len(chunk)
                total_upload_bytes += len(chunk)
                if file_size > MAX_SINGLE_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file '{fname}' exceeds the maximum allowed size of 10 MB.",
                    )
                if total_upload_bytes > MAX_TOTAL_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Total uploaded payload exceeds the maximum allowed size of 25 MB.",
                    )
                chunks.append(chunk)
            content = b"".join(chunks)
            if fname.lower().endswith(".zip"):
                uploaded_zips.append((fname, content))
            else:
                doc_text = extract_text_from_file(fname, content)
                extracted_docs.append(f"### Document: {fname}\n\n{doc_text}")

    user_prompt = user_requirement.strip() if user_requirement else ""
    full_requirement = user_prompt

    docs_block = None
    if extracted_docs:
        docs_block = "\n\n".join(extracted_docs)
        if full_requirement:
            full_requirement = f"{full_requirement}\n\n## Attached Specifications:\n\n{docs_block}"
        else:
            full_requirement = docs_block

    detected_framework = detect_target_framework(full_requirement)

    project = None
    if project_id:
        try:
            p_uuid = uuid.UUID(project_id)
            project = db.query(ProjectORM).filter_by(id=p_uuid).first()
        except ValueError:
            pass

    if not project:
        base_name = None
        if files and files[0].filename:
            base_name = files[0].filename.rsplit(".", 1)[0]
        proj_name = project_name or base_name or (user_prompt[:30].strip() if user_prompt else "Software Project")

        project = ProjectORM(
            name=proj_name,
            target_framework=detected_framework,
            status=ProjectStatus.ACTIVE.value,
        )
        db.add(project)
        db.commit()
    else:
        if detected_framework and detected_framework != project.target_framework:
            project.target_framework = detected_framework
            db.commit()

    from src.api.routes.projects import ensure_project_agent_configs
    ensure_project_agent_configs(project.id, db)

    # Extract uploaded .zip project archives safely into workspace/{project.id}/channel-app/
    imported_zip_summary = ""
    if uploaded_zips:
        from src.domain.text_utils import extract_project_zip_safely

        channel_dir = ensure_project_workspace(project.id, project_name=project.name, db=db) / "channel-app"
        total_extracted: list[str] = []
        zip_fw: str | None = None
        for zname, zbytes in uploaded_zips:
            try:
                ext_paths, fw = extract_project_zip_safely(zbytes, channel_dir)
                total_extracted.extend(ext_paths)
                if fw and not zip_fw:
                    zip_fw = fw
            except Exception as exc:  # noqa: BLE001 - zip extraction error logged and skipped
                logger.warning(f"Failed to extract uploaded zip {zname}: {exc}")
        if zip_fw:
            detected_framework = zip_fw
            project.target_framework = zip_fw
            db.commit()
        if total_extracted:
            zip_names = ", ".join(z[0] for z in uploaded_zips)
            imported_zip_summary = (
                f"Imported {len(total_extracted)} source file(s) from `{zip_names}` into `channel-app/` "
                f"(detected stack: `{project.target_framework}`)."
            )
            if not user_prompt:
                user_prompt = imported_zip_summary

    # 0. Pre-LLM Guardrail Gatekeeper (Document Indirect-Injection/Secret Scan + Prompt PII/Injection Scan)
    guardrail = PreLLMGuardrailService.get_instance()
    if docs_block:
        doc_guard = guardrail.evaluate_document(docs_block)
        if doc_guard.passed:
            sem_doc = await guardrail.evaluate_semantic_injection(doc_guard.sanitized_text)
            if not sem_doc.passed:
                doc_guard = sem_doc
        if not doc_guard.passed:
            save_chat_message(db, project.id, "user", user_prompt or "Uploaded specification document")
            save_chat_message(
                db,
                project.id,
                "assistant",
                doc_guard.refusal_message or "Document blocked by safety guardrails.",
                metadata={"guardrail_blocked": True, "category": doc_guard.rejection_category, "tokens_used": 0},
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message=doc_guard.rejection_category or "Document blocked by safety guardrails.",
                is_greeting=True,
                assistant_reply=doc_guard.refusal_message,
            )
        docs_block = doc_guard.sanitized_text

    # Persist sanitized requirements / specifications document to disk for long-term project context
    if docs_block and project:
        try:
            srs_dir = ensure_project_workspace(project.id, project_name=project.name, db=db) / "docs"
            srs_dir.mkdir(parents=True, exist_ok=True)
            srs_path = srs_dir / "SRS.md"
            srs_path.write_text(docs_block, encoding="utf-8")
        except OSError as e:
            logger.warning(f"Failed to persist SRS document to disk: {e}")

    # Check if user is replying to a framework clarification question
    is_answering, restored_req, ans_fw = check_is_answering_clarification(db, project, user_prompt or full_requirement)
    if is_answering:
        full_requirement = restored_req
        user_prompt = restored_req
        detected_framework = ans_fw

    has_active_context = False
    if project:
        from src.infrastructure.db.models import ConversationORM, MessageORM
        conv = db.query(ConversationORM).filter_by(project_id=project.id).first()
        if conv and db.query(MessageORM).filter_by(conversation_id=conv.id).count() > 0 or (resolve_project_workspace(project.id, project_name=project.name, db=db) / "docs" / "SRS.md").exists():
            has_active_context = True

    if user_prompt:
        guardrail_result = guardrail.evaluate(
            user_text=user_prompt,
            project_name=project.name,
            has_attached_files=bool(files),
            has_active_context=has_active_context,
            redact_pii=True,
        )
        if guardrail_result.passed:
            sem_user = await guardrail.evaluate_semantic_injection(guardrail_result.sanitized_text)
            if not sem_user.passed:
                guardrail_result = sem_user
        elif guardrail_result.rejection_category == "OUT_OF_SCOPE":
            guardrail_result = await guardrail.evaluate_semantic_scope(
                guardrail_result, db=db, project_id=project.id
            )
        if not guardrail_result.passed:
            save_chat_message(db, project.id, "user", guardrail_result.sanitized_text)
            save_chat_message(
                db,
                project.id,
                "assistant",
                guardrail_result.refusal_message or "Query blocked by safety guardrails.",
                metadata={"guardrail_blocked": True, "category": guardrail_result.rejection_category, "tokens_used": 0},
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message=guardrail_result.rejection_category or "Input blocked by safety guardrails.",
                is_greeting=True,
                assistant_reply=guardrail_result.refusal_message,
            )
        user_prompt = guardrail_result.sanitized_text

    if docs_block:
        full_requirement = (
            f"{user_prompt}\n\n## Attached Specifications:\n\n{docs_block}"
            if user_prompt
            else docs_block
        )
    else:
        full_requirement = user_prompt

    # Check for Git Push Intent
    git_push_resp = handle_git_push_intent(user_prompt or full_requirement, str(project.id), db)
    if git_push_resp:
        return git_push_resp

    solo_agent = (
        target_agent.strip().lower()
        if target_agent and target_agent.strip().lower() in ("agent1", "agent2", "agent3", "agent4", "agent5")
        else None
    )

    # Check for Live Project Execution Intent (Run / Stop) — never hijack explicit solo-agent runs
    exec_resp = handle_project_execution_intent(
        user_prompt or full_requirement, str(project.id), db, solo_agent=solo_agent
    )
    if exec_resp:
        return exec_resp

    if solo_agent and not is_answering and user_prompt:
        boundary_res = guardrail.evaluate_agent_boundary(solo_agent, user_prompt)
        if not boundary_res.passed:
            save_chat_message(db, project.id, "user", user_prompt)
            boundary_suggestions = (
                [
                    {
                        "agentId": boundary_res.recommended_agent,
                        "label": f"Switch to {boundary_res.recommended_label or boundary_res.recommended_agent}",
                        "prompt": user_prompt,
                        "reason": "Run this request with the recommended modular agent",
                    }
                ]
                if boundary_res.recommended_agent
                else []
            )
            save_chat_message(
                db,
                project.id,
                solo_agent,
                boundary_res.refusal_message or "Request outside this agent's domain boundary.",
                metadata={
                    "guardrail_blocked": True,
                    "category": boundary_res.rejection_category,
                    "tokens_used": 0,
                    "nextAgentSuggestions": boundary_suggestions,
                },
            )
            return StartWorkflowResponse(
                project_id=project.id,
                status="GUARDRAIL_BLOCKED",
                message=boundary_res.rejection_category or "AGENT_BOUNDARY_VIOLATION",
                is_greeting=True,
                assistant_reply=boundary_res.refusal_message,
            )

    if (
        not is_answering
        and not uploaded_zips
        and not is_explicit_gate_button(user_prompt or full_requirement)
    ):
        # Pure LLM Conversational Supervisor for Unified & Modular SRS/BRD uploads
            from src.application.routing.supervisor import evaluate_with_supervisor

            sup_mp = await evaluate_with_supervisor(
                user_text=user_prompt or "Please review the attached requirements document.",
                project=project,
                db=db,
                attached_srs=docs_block or "",
                solo_agent=solo_agent,
            )
            if sup_mp is not None:
                if sup_mp.detected_framework:
                    detected_framework = sup_mp.detected_framework
                    if project.target_framework != sup_mp.detected_framework:
                        project.target_framework = sup_mp.detected_framework
                        db.commit()
                if sup_mp.action == "CHAT":
                    save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                    mp_chat_meta: dict[str, Any] = {}
                    if sup_mp.telemetry:
                        mp_chat_meta["telemetry"] = sup_mp.telemetry
                    proj_ws_mp_chat = resolve_project_workspace(project.id, project_name=project.name, db=db)
                    if not solo_agent and not (proj_ws_mp_chat / "docs" / "TECHNICAL_DESIGN.md").exists():
                        mp_chat_meta["nextAgentSuggestions"] = [
                            {
                                "agentId": "unified",
                                "label": "Proceed with Defaults & Start Pipeline",
                                "prompt": "Proceed with defaults and start building.",
                                "reason": "Launch Agent 1 with smart engineering defaults",
                            }
                        ]
                    save_chat_message(
                        db,
                        project.id,
                        solo_agent or "assistant",
                        sup_mp.reply,
                        metadata=mp_chat_meta or None,
                    )
                    return StartWorkflowResponse(
                        project_id=project.id,
                        status="CONVERSATION",
                        message="Conversational Supervisor response.",
                        is_greeting=True,
                        assistant_reply=sup_mp.reply,
                    )
                if sup_mp.action == "SWITCH_AGENT" and solo_agent:
                    rec_agent = sup_mp.recommended_agent
                    label_map = {
                        "agent1": "Agent 1 (Doc Reviewer)",
                        "agent2": "Agent 2 (Mock API)",
                        "agent3": "Agent 3 (Main Coder)",
                        "agent4": "Agent 4 (QA Engineer)",
                        "agent5": "Agent 5 (Security Reviewer)",
                    }
                    suggestions = (
                        [
                            {
                                "agentId": rec_agent,
                                "label": f"Switch to {label_map.get(rec_agent, rec_agent)}",
                                "prompt": user_prompt or full_requirement,
                                "reason": "Run this request with the recommended modular agent",
                            }
                        ]
                        if rec_agent
                        else []
                    )
                    save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                    save_chat_message(
                        db,
                        project.id,
                        solo_agent,
                        sup_mp.reply,
                        metadata={
                            "nextAgentSuggestions": suggestions,
                            **({"telemetry": sup_mp.telemetry} if sup_mp.telemetry else {}),
                        },
                    )
                    return StartWorkflowResponse(
                        project_id=project.id,
                        status="CONVERSATION",
                        message="Recommended switching modular agent.",
                        is_greeting=True,
                        assistant_reply=sup_mp.reply,
                    )
                if sup_mp.action == "EXECUTE_AGENT" and solo_agent:
                    hard_mp_boundary = guardrail.evaluate_agent_boundary(solo_agent, user_prompt or full_requirement)
                    if not hard_mp_boundary.passed:
                        save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                        b_mp_suggestions = (
                            [
                                {
                                    "agentId": hard_mp_boundary.recommended_agent,
                                    "label": f"Switch to {hard_mp_boundary.recommended_label or hard_mp_boundary.recommended_agent}",
                                    "prompt": user_prompt or full_requirement,
                                    "reason": "Run this request with the recommended modular agent",
                                }
                            ]
                            if hard_mp_boundary.recommended_agent
                            else []
                        )
                        save_chat_message(
                            db,
                            project.id,
                            solo_agent,
                            hard_mp_boundary.refusal_message or "Request outside this agent's domain boundary.",
                            metadata={
                                "guardrail_blocked": True,
                                "category": hard_mp_boundary.rejection_category,
                                "nextAgentSuggestions": b_mp_suggestions,
                            },
                        )
                        return StartWorkflowResponse(
                            project_id=project.id,
                            status="GUARDRAIL_BLOCKED",
                            message=hard_mp_boundary.rejection_category or "AGENT_BOUNDARY_VIOLATION",
                            is_greeting=True,
                            assistant_reply=hard_mp_boundary.refusal_message,
                        )
                    if sup_mp.handoff_brief:
                        full_requirement = (
                            f"{sup_mp.handoff_brief}\n\n## Attached Specifications:\n\n{docs_block}"
                            if docs_block
                            else sup_mp.handoff_brief
                        )
                    proj_ws_mp_solo = resolve_project_workspace(project.id, project_name=project.name, db=db)
                    prereq_ok, prereq_msg, prereq_suggestions = _check_solo_prerequisites(
                        solo_agent, proj_ws_mp_solo, has_attached_docs=bool(files)
                    )
                    if not prereq_ok and prereq_msg:
                        save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                        save_chat_message(
                            db,
                            project.id,
                            solo_agent,
                            prereq_msg,
                            metadata={"nextAgentSuggestions": prereq_suggestions},
                        )
                        return StartWorkflowResponse(
                            project_id=project.id,
                            status="PREREQUISITE_MISSING",
                            message="Prerequisite missing for selected modular agent.",
                            is_greeting=True,
                            assistant_reply=prereq_msg,
                        )
                    is_answering = True
                elif sup_mp.action == "START_PIPELINE":
                    if sup_mp.handoff_brief:
                        full_requirement = (
                            f"{sup_mp.handoff_brief}\n\n## Attached Specifications:\n\n{docs_block}"
                            if docs_block
                            else sup_mp.handoff_brief
                        )
                    is_answering = True
                elif sup_mp.action == "FIX_CODE":
                    full_requirement = (
                        f"Fix the following issues in code so QA can retest:\n"
                        f"{sup_mp.handoff_brief or full_requirement}"
                    )
                    is_answering = True
                elif sup_mp.action == "RUN_QA":
                    solo_agent = "agent4"
                    is_answering = True
                elif sup_mp.action == "RUN_SECURITY":
                    solo_agent = "agent5"
                    is_answering = True

    if not is_answering:
        # Semantic Intent Router (handles Unified Pipeline & ALL 5 Modular Agents conversational Q&A vs execution)
        if user_prompt and not uploaded_zips:
            semantic_intent = await classify_user_intent_semantic(
                user_text=user_prompt,
                has_attached_files=bool(files),
                db=db,
                project_id=project.id,
                target_agent=solo_agent,
            )
            if semantic_intent == "QA_REVIEW":
                qa_resp = await handle_qa_explanation_intent(
                    user_text=user_prompt,
                    project_id=str(project.id),
                    db=db,
                    attached_context=docs_block,
                    force_qa=True,
                    active_agent=solo_agent or "agent1",
                )
                if qa_resp:
                    return qa_resp

        if not files and is_conversational_or_greeting(full_requirement):
            reply = (
                _build_solo_greeting_reply(solo_agent)
                if solo_agent
                else (
                    "Welcome to AAISE!\n\n"
                    "Please upload your Software Requirements Specification (SRS) or describe the application "
                    "you want to build below. Our multi-agent engineering team will design, implement, test, and verify it for you."
                )
            )
            save_chat_message(db, project.id, "user", full_requirement)
            save_chat_message(db, project.id, solo_agent or "assistant", reply)

            return StartWorkflowResponse(
                project_id=project.id,
                status="CONVERSATION",
                message="Greeting received.",
                is_greeting=True,
                assistant_reply=reply,
            )

        proj_ws_mp = resolve_project_workspace(project.id, project_name=project.name, db=db)
        tdd_exists_mp = (proj_ws_mp / "docs" / "TECHNICAL_DESIGN.md").exists()

        from src.application.agents.doc_reviewer import detect_requested_standalone_doc

        requested_mp_doc = detect_requested_standalone_doc(user_prompt or full_requirement)
        is_mp_business_doc_only = bool(
            requested_mp_doc and requested_mp_doc.get("doc_type") in ("SRS", "BRD", "PRD")
        )

        # Check if Tech Stack / Architecture Clarification is required
        skip_mp_clarification = (
            solo_agent in ("agent4", "agent5")
            or is_mp_business_doc_only
            or bool(uploaded_zips)
            or (solo_agent in ("agent2", "agent3") and tdd_exists_mp)
        )
        if not skip_mp_clarification and is_clarification_required(project, detected_framework):
            clarification_msg = build_clarification_prompt(full_requirement, detected_framework)
            save_chat_message(db, project.id, "user", user_prompt or full_requirement)
            save_chat_message(db, project.id, "assistant", clarification_msg)
            return StartWorkflowResponse(
                project_id=project.id,
                status="CLARIFICATION_REQUIRED",
                message="Please confirm your target tech stack and technical preferences.",
                is_greeting=True,
                assistant_reply=clarification_msg,
            )

        if solo_agent:
            prereq_ok, prereq_msg, prereq_suggestions = _check_solo_prerequisites(
                solo_agent, proj_ws_mp, has_attached_docs=bool(files)
            )
            if not prereq_ok and prereq_msg:
                save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                save_chat_message(
                    db,
                    project.id,
                    solo_agent,
                    prereq_msg,
                    metadata={"nextAgentSuggestions": prereq_suggestions},
                )
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="PREREQUISITE_MISSING",
                    message="Prerequisite missing for selected modular agent.",
                    is_greeting=True,
                    assistant_reply=prereq_msg,
                )

    if detected_framework and detected_framework != project.target_framework:
        project.target_framework = detected_framework
        db.commit()

    from src.api.routes.projects import ensure_project_agent_configs
    ensure_project_agent_configs(project.id, db)

    proj_ws_mp_disc = resolve_project_workspace(project.id, project_name=project.name, db=db)
    if (
        not uploaded_zips
        and not is_answering
        and not (proj_ws_mp_disc / "docs" / "TECHNICAL_DESIGN.md").exists()
        and solo_agent in (None, "agent1")
    ):
        from src.application.agents.doc_reviewer import detect_requested_standalone_doc

        mp_req_doc = detect_requested_standalone_doc(user_prompt or full_requirement)
        if not (mp_req_doc and mp_req_doc.get("doc_type") in ("SRS", "BRD", "PRD")):
            discovery_msg = await analyze_requirement_gaps_for_discovery_llm(
                user_prompt or full_requirement,
                srs_text=docs_block or "",
                db=db,
                project_id=project.id,
            )
            if discovery_msg:
                save_chat_message(db, project.id, "user", user_prompt or full_requirement)
                save_chat_message(db, project.id, "assistant", discovery_msg)
                return StartWorkflowResponse(
                    project_id=project.id,
                    status="CLARIFICATION_REQUIRED",
                    message="Please clarify detected requirement gaps or skip to use smart defaults.",
                    is_greeting=True,
                    assistant_reply=discovery_msg,
                )

    run = (
        db.query(WorkflowRunORM)
        .filter_by(project_id=project.id)
        .order_by(WorkflowRunORM.created_at.desc())
        .first()
    )

    if not run or run.status in ("COMPLETED", "FAILED", "CANCELLED"):
        run = WorkflowRunORM(
            project_id=project.id,
            current_phase="SPECIFICATION",
            status="RUNNING",
        )

        db.add(run)

        db.commit()
    else:
        run.status = "RUNNING"
        tdd_path = resolve_project_workspace(project.id, project_name=project.name, db=db) / "docs" / "TECHNICAL_DESIGN.md"
        if not tdd_path.exists():
            run.current_phase = "SPECIFICATION"
        db.commit()

    save_chat_message(db, project.id, "user", full_requirement)

    if solo_agent:
        solo_intro = {
            "agent1": "Running Agent 1 (Documentation Reviewer) in solo mode — generating/revising TDD & Test Specifications...",
            "agent2": "Running Agent 2 (Mock Vendor API Developer) in solo mode — building & verifying mock-vendor-api...",
            "agent3": "Running Agent 3 (Main Coding Agent) in solo mode — synthesizing/patching channel-app & verifying build...",
            "agent4": "Running Agent 4 (Independent QA Engineer) in solo mode — executing live black-box & unit test verification...",
            "agent5": "Running Agent 5 (Security Reviewer) in solo mode — performing read-only SAST & CWE vulnerability audit...",
        }
        save_chat_message(db, project.id, solo_agent, solo_intro[solo_agent])
        background_tasks.add_task(
            _run_orchestrator_job, project.id, full_requirement, run.id, solo_agent
        )
    else:
        save_chat_message(
            db,
            project.id,
            "agent1",
            "Analyzing software requirements and architecture boundaries. Generating Technical Design Document (TDD) and Test Specifications...",
        )
        background_tasks.add_task(_run_orchestrator_job, project.id, full_requirement, run.id)

    return StartWorkflowResponse(
        workflow_run_id=run.id,
        project_id=project.id,
        status="RUNNING",
        message=f"Workflow initialized with documents. Target framework: {detected_framework}",
        is_greeting=False,
    )


@router.get("/{project_id}/artifacts")
def get_project_artifacts(
    project_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    ensure_project_access(db, current_user, project_id)

    files = db.query(ProjectFileORM).filter_by(project_id=project_id).all()

    result = []

    seen_paths = set()

    for f in files:
        rel = f.file_name or Path(f.file_path).name

        if "TECHNICAL_DESIGN" in f.file_type:
            rel = "docs/TECHNICAL_DESIGN.md"

        elif "TEST_SPECIFICATION" in f.file_type:
            rel = "docs/XUNIT_TEST_SPEC.md"

        elif f.file_type in ("SRS", "BRD", "HLD", "LLD", "PRD", "API_SPEC"):
            rel = f"docs/{Path(f.file_name or f.file_path).name}"

        seen_paths.add(rel)

        result.append(
            {
                "id": str(f.id),
                "file_path": rel,
                "file_type": f.file_type,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
        )

    git_service = GitService(db=db)
    workspace_dir = resolve_project_workspace(project_id, db=db, base_dir=git_service.base_workspace_dir)
    if not workspace_dir.exists():
        workspace_dir = resolve_project_workspace(project_id, db=db, base_dir="./workspace")

    if workspace_dir.exists():
        docs_dir = workspace_dir / "docs"

        if docs_dir.exists():
            for p in docs_dir.glob("*.md"):
                rel = f"docs/{p.name}"

                if rel not in seen_paths:
                    seen_paths.add(rel)

                    result.append(
                        {
                            "id": str(uuid.uuid4()),
                            "file_path": rel,
                            "file_type": "TECHNICAL_DESIGN"
                            if "DESIGN" in p.name
                            else "TEST_SPECIFICATION",
                            "created_at": None,
                        }
                    )

        import os

        skip_dirs = {
            ".git",
            "node_modules",
            ".next",
            "bin",
            "obj",
            "__pycache__",
            ".vs",
            ".pytest_cache",
        }

        for sub_name, ftype in (
            ("mock-vendor-api", "MOCK_CODE"),
            ("channel-app", "CODE"),
            ("frontend", "FRONTEND_CODE"),
        ):
            sub_dir = workspace_dir / sub_name
            if not sub_dir.exists():
                continue
            for root, dirs, walk_files in os.walk(sub_dir):
                dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".")]
                for fname in walk_files:
                    if fname.startswith("."):
                        continue
                    p = Path(root) / fname
                    rel_p = str(p.relative_to(workspace_dir)).replace("\\", "/")
                    if rel_p not in seen_paths:
                        seen_paths.add(rel_p)
                        result.append(
                            {
                                "id": str(uuid.uuid4()),
                                "file_path": rel_p,
                                "file_type": ftype,
                                "created_at": None,
                            }
                        )

    return result


@router.post("/approval/resolve", response_model=ResolveApprovalResponse)
def resolve_approval_endpoint(
    req: ResolveApprovalRequest,
    background_tasks: BackgroundTasks,
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)
    ),
    db: Session = Depends(get_db),
) -> Any:
    existing_approval = db.query(HumanApprovalORM).filter_by(id=req.approval_id).first()
    if existing_approval is not None:
        existing_run = db.query(WorkflowRunORM).filter_by(id=existing_approval.workflow_run_id).first()
        if existing_run is not None:
            ensure_project_access(db, current_user, existing_run.project_id)
        if (
            existing_approval.gate_type == ApprovalGateType.BUDGET_PAUSED.value
            and not current_user.is_bypass
            and current_user.role not in (UserRole.ADMIN, UserRole.ARCHITECT)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only ADMIN or ARCHITECT roles may approve or reject token budget top-ups.",
            )

    engine = ApprovalEngine(db=db)

    sanitized_comments = req.comments
    if req.comments and req.comments.strip():
        guardrail = PreLLMGuardrailService.get_instance()
        comment_guard = guardrail.evaluate(
            user_text=req.comments,
            has_active_context=True,
            redact_pii=True,
        )
        if not comment_guard.passed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=comment_guard.refusal_message or "Revision comments blocked by input safety guardrails.",
            )
        sanitized_comments = comment_guard.sanitized_text

    try:
        resolved = engine.resolve_approval(
            approval_id=req.approval_id,
            approved=req.approved,
            reviewer_comments=sanitized_comments,
        )
        resolved.updated_by = current_user.username

        db.commit()

        if req.approved:
            run = db.query(WorkflowRunORM).filter_by(id=resolved.workflow_run_id).first()

            if run:
                run.status = "RUNNING"

                if resolved.gate_type == "SPECIFICATION":
                    run.current_phase = "DEVELOPMENT"
                    msg = "Specifications approved. Proceed with implementation."
                elif resolved.gate_type == "MOCK_DEVELOPMENT":
                    run.current_phase = "DEVELOPMENT"
                    msg = "Mock Vendor API approved. Proceed with Channel Application implementation."
                elif resolved.gate_type == "DEVELOPMENT":
                    run.current_phase = "QA_VERIFICATION"
                    msg = "Channel Application implementation approved. Proceed with QA contract testing."
                elif resolved.gate_type == "QA_VERIFICATION":
                    run.current_phase = "SECURITY_AUDIT"
                    msg = "QA Verification approved. Proceed with Security SAST Audit."
                elif resolved.gate_type == "SECURITY_AUDIT":
                    run.current_phase = "RELEASE"
                    msg = "Security Audit approved. Proceed with Release Promotion."
                elif resolved.gate_type == ApprovalGateType.BUDGET_PAUSED.value:
                    from src.application.guardrails.limits import ExecutionLimitsGuard
                    from src.infrastructure.config import settings as _app_settings
                    from src.infrastructure.db.models import WorkflowCheckpointORM
                    from src.infrastructure.observability import record_workflow_event

                    cp = (
                        db.query(WorkflowCheckpointORM)
                        .filter_by(workflow_run_id=run.id, checkpoint_key="budget_paused")
                        .order_by(WorkflowCheckpointORM.version.desc())
                        .first()
                    )
                    cp_data = json.loads(cp.state_data) if cp and cp.state_data else {}
                    restored_phase = str(cp_data.get("previous_phase") or "DEVELOPMENT")
                    budget_scope = str(cp_data.get("scope") or "project")
                    grant_amount = int(_app_settings.AAISE_BUDGET_APPROVAL_GRANT_TOKENS)
                    new_eff_limit = ExecutionLimitsGuard.grant_budget_top_up(
                        db,
                        run.project_id,
                        scope=budget_scope,
                        grant_tokens=grant_amount,
                        actor=current_user.username,
                    )
                    record_workflow_event(
                        db,
                        run.id,
                        "WORKFLOW_BUDGET_GRANTED",
                        phase=restored_phase,
                        payload={
                            "approver": current_user.username,
                            "scope": budget_scope,
                            "grant_tokens": grant_amount,
                            "new_effective_limit": new_eff_limit,
                            "approval_id": str(resolved.id),
                        },
                        commit=False,
                    )
                    run.current_phase = restored_phase
                    msg = f"Budget top-up (+{grant_amount:,} tokens) approved by {current_user.username}. Resuming from {restored_phase}."
                else:
                    run.current_phase = "DEVELOPMENT"
                    msg = f"{resolved.gate_type} approved. Proceeding."

                db.commit()

                save_chat_message(
                    db,
                    run.project_id,
                    "user",
                    msg,
                )

                background_tasks.add_task(
                    _run_orchestrator_job,
                    run.project_id,
                    msg,
                    run.id,
                )

        else:
            run = db.query(WorkflowRunORM).filter_by(id=resolved.workflow_run_id).first()

            if run and resolved.gate_type == ApprovalGateType.BUDGET_PAUSED.value:
                from src.infrastructure.config import settings as _app_settings
                from src.infrastructure.db.models import utc_now
                from src.infrastructure.observability import record_workflow_event

                run.status = "CANCELLED"
                run.completed_at = utc_now()
                record_workflow_event(
                    db,
                    run.id,
                    "WORKFLOW_CANCELLED",
                    phase="BUDGET_PAUSED",
                    payload={"reason": "budget_top_up_rejected", "approver": current_user.username},
                    commit=False,
                )
                db.commit()
                if (_app_settings.AAISE_EXECUTION_MODE or "local").strip().lower() == "docker":
                    from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner

                    DockerSandboxRunner().cleanup_workflow_resources(str(run.id))
            elif run:
                run.status = "RUNNING"
                run.current_phase = resolved.gate_type
                db.commit()

                feedback = (
                    sanitized_comments or ""
                ).strip() or "Please revise according to requested changes."

                save_chat_message(
                    db,
                    run.project_id,
                    "user",
                    f"Requested Changes for {resolved.gate_type}:\n{feedback}",
                )

                save_chat_message(
                    db,
                    run.project_id,
                    "assistant",
                    f"Analyzing requested changes for {resolved.gate_type}. Revising...",
                )

                background_tasks.add_task(
                    _run_orchestrator_job,
                    run.project_id,
                    f"Please revise {resolved.gate_type} according to the following changes requested by the reviewer:\n\n{feedback}",
                    run.id,
                )

        return ResolveApprovalResponse(
            approval_id=resolved.id,
            status=resolved.status,
            reviewer_comments=resolved.reviewer_comments,
        )

    except ApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


TERMINAL_WORKFLOW_STATUSES = frozenset({"COMPLETED", "FAILED", "CANCELLED", "RELEASE_BLOCKED"})


@router.get("/notifications", status_code=status.HTTP_200_OK)
def list_notifications_endpoint(
    project_id: uuid.UUID | None = Query(default=None),
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if project_id is not None:
        ensure_project_access(db, current_user, project_id)

    engine = ApprovalEngine(db=db)
    swept = engine.sweep_stale_approvals()
    if swept["warnings"] or swept["escalations"]:
        db.commit()

    accessible_ids = get_accessible_project_ids(db, current_user)
    query = db.query(NotificationORM)
    unread_count_q = db.query(NotificationORM).filter(NotificationORM.is_read.is_(False))

    if accessible_ids is not None:
        if not accessible_ids:
            return {
                "unread_count": 0,
                "notifications": [],
                "swept": {"warnings": len(swept["warnings"]), "escalations": len(swept["escalations"])},
            }
        query = query.filter(NotificationORM.project_id.in_(accessible_ids))
        unread_count_q = unread_count_q.filter(NotificationORM.project_id.in_(accessible_ids))

    if not current_user.is_bypass and current_user.role != UserRole.ADMIN and current_user.id is not None:
        recipient_filter = (NotificationORM.recipient_user_id.is_(None)) | (
            NotificationORM.recipient_user_id == current_user.id
        )
        query = query.filter(recipient_filter)
        unread_count_q = unread_count_q.filter(recipient_filter)

    if project_id is not None:
        query = query.filter(NotificationORM.project_id == project_id)
        unread_count_q = unread_count_q.filter(NotificationORM.project_id == project_id)
    if unread_only:
        query = query.filter(NotificationORM.is_read.is_(False))

    items = query.order_by(NotificationORM.created_date.desc()).limit(limit).all()

    return {
        "unread_count": unread_count_q.count(),
        "notifications": [
            {
                "id": str(n.id),
                "project_id": str(n.project_id),
                "workflow_run_id": str(n.workflow_run_id),
                "approval_id": str(n.approval_id),
                "recipient_user_id": str(n.recipient_user_id) if n.recipient_user_id else None,
                "event_type": n.event_type,
                "severity": n.severity,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_date.isoformat() if n.created_date else None,
            }
            for n in items
        ],
        "swept": {
            "warnings": len(swept["warnings"]),
            "escalations": len(swept["escalations"]),
        },
    }


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_200_OK)
def mark_notification_read_endpoint(
    notification_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    notif = db.query(NotificationORM).filter_by(id=notification_id).first()
    if not notif:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    ensure_project_access(db, current_user, notif.project_id)
    if (
        not current_user.is_bypass
        and current_user.role != UserRole.ADMIN
        and notif.recipient_user_id is not None
        and notif.recipient_user_id != current_user.id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to modify this notification.")
    notif.is_read = True
    notif.updated_by = current_user.username
    db.commit()
    return {"id": str(notif.id), "is_read": True}


@router.get("/{run_id}/status", status_code=status.HTTP_200_OK)
def get_workflow_status_endpoint(
    run_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = db.query(WorkflowRunORM).filter_by(id=run_id).first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    ensure_project_access(db, current_user, run.project_id)

    engine = ApprovalEngine(db=db)
    swept = engine.sweep_stale_approvals(workflow_run_id=run_id)
    if swept["warnings"] or swept["escalations"]:
        db.commit()
        db.refresh(run)

    approvals = (
        db.query(HumanApprovalORM)
        .filter(
            HumanApprovalORM.workflow_run_id == run_id,
            HumanApprovalORM.status.in_(["PENDING", "ESCALATED"]),
        )
        .order_by(HumanApprovalORM.requested_at.desc())
        .all()
    )
    return {
        "workflow_run_id": str(run.id),
        "project_id": str(run.project_id),
        "status": run.status,
        "current_phase": run.current_phase,
        "active_approvals": [
            {
                "id": str(a.id),
                "gate_type": a.gate_type,
                "status": a.status,
                "requested_at": a.requested_at.isoformat() if a.requested_at else None,
                "expires_at": a.expires_at.isoformat() if a.expires_at else None,
                "escalated_at": a.escalated_at.isoformat() if a.escalated_at else None,
            }
            for a in approvals
        ],
    }


@router.get("/{run_id}/stream")
async def stream_workflow_events(
    run_id: uuid.UUID,
    request: Request,
    poll_interval: float = 0.5,
    max_seconds: float = 1200.0,
    current_user: AuthenticatedUser = Depends(get_sse_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    run = db.query(WorkflowRunORM).filter_by(id=run_id).first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    ensure_project_access(db, current_user, run.project_id)

    clamped_poll = max(0.05, min(float(poll_interval), 5.0))
    clamped_max = max(0.2, min(float(max_seconds), 1800.0))

    async def event_generator() -> AsyncGenerator[str, None]:
        started_at = asyncio.get_running_loop().time()
        last_state: tuple[str, str] | None = None
        emitted_approvals: set[str] = set()
        heartbeat_counter = 0

        while True:
            if await request.is_disconnected():
                break

            db.expire_all()
            current_run = db.query(WorkflowRunORM).filter_by(id=run_id).first()
            if not current_run:
                yield f"data: {json.dumps({'event': 'stream_end', 'status': 'FAILED', 'phase': 'UNKNOWN', 'terminal': True, 'error': 'Workflow run no longer exists.'})}\n\n"
                break

            cur_phase = str(current_run.current_phase or "INITIALIZING")
            cur_status = str(current_run.status or "RUNNING").upper()
            state_pair = (cur_phase, cur_status)

            if last_state is None:
                yield f"data: {json.dumps({'event': 'phase_started', 'run_id': str(run_id), 'phase': cur_phase, 'status': cur_status})}\n\n"
                last_state = state_pair
            elif state_pair != last_state:
                yield f"data: {json.dumps({'event': 'phase_changed', 'run_id': str(run_id), 'phase': cur_phase, 'status': cur_status})}\n\n"
                last_state = state_pair

            approval = (
                db.query(HumanApprovalORM)
                .filter(
                    HumanApprovalORM.workflow_run_id == current_run.id,
                    HumanApprovalORM.status.in_(["PENDING", "ESCALATED"]),
                )
                .order_by(HumanApprovalORM.requested_at.desc())
                .first()
            )
            if approval and str(approval.id) not in emitted_approvals:
                emitted_approvals.add(str(approval.id))
                yield f"data: {json.dumps({'event': 'approval_requested', 'run_id': str(run_id), 'approval_id': str(approval.id), 'gate_type': approval.gate_type})}\n\n"

            sweep_res = ApprovalEngine(db=db).sweep_stale_approvals(workflow_run_id=current_run.id)
            if sweep_res["warnings"] or sweep_res["escalations"]:
                db.commit()
            for warn in sweep_res["warnings"]:
                yield f"data: {json.dumps({'event': 'approval_warning', 'run_id': str(run_id), **warn})}\n\n"
            for esc in sweep_res["escalations"]:
                yield f"data: {json.dumps({'event': 'approval_escalated', 'run_id': str(run_id), **esc})}\n\n"

            if cur_status in TERMINAL_WORKFLOW_STATUSES:
                yield f"data: {json.dumps({'event': 'stream_end', 'run_id': str(run_id), 'phase': cur_phase, 'status': cur_status, 'terminal': True})}\n\n"
                break

            if cur_status == "AWAITING_APPROVAL" or (approval is not None and cur_status != "RUNNING"):
                yield f"data: {json.dumps({'event': 'stream_end', 'run_id': str(run_id), 'phase': cur_phase, 'status': 'AWAITING_APPROVAL', 'terminal': True})}\n\n"
                break

            elapsed = asyncio.get_running_loop().time() - started_at
            if elapsed >= clamped_max:
                yield f"data: {json.dumps({'event': 'stream_timeout', 'run_id': str(run_id), 'phase': cur_phase, 'status': cur_status, 'terminal': False})}\n\n"
                break

            heartbeat_counter += 1
            if heartbeat_counter % 10 == 0:
                yield f"data: {json.dumps({'event': 'heartbeat', 'run_id': str(run_id), 'phase': cur_phase, 'status': cur_status})}\n\n"

            await asyncio.sleep(clamped_poll)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{run_id}/cancel", status_code=status.HTTP_200_OK)
async def cancel_workflow_run(
    run_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)
    ),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    print("[DEBUG CANCEL] 1. Enter cancel_workflow_run", flush=True)
    run = db.query(WorkflowRunORM).filter_by(id=run_id).first()
    print("[DEBUG CANCEL] 2. Queried run:", run, flush=True)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    ensure_project_access(db, current_user, run.project_id)

    already_cancelled = (run.status == "CANCELLED")
    run.status = "CANCELLED"
    db.commit()
    print("[DEBUG CANCEL] 3. db.commit() done", flush=True)

    # 1. Instantly interrupt in-flight asyncio task
    task = ACTIVE_WORKFLOW_TASKS.get(run_id) or ACTIVE_WORKFLOW_TASKS.get(run.project_id)
    if task and not task.done():
        task.cancel()
    print("[DEBUG CANCEL] 4. task cancelled", flush=True)

    # 2. Terminate background processes via singleton instance
    try:
        from src.infrastructure.execution.process_manager import ProjectProcessManager
        pm = ProjectProcessManager.get_instance()
        print("[DEBUG CANCEL] 5. Stopping project channel-app", flush=True)
        pm.stop_project(run.project_id, "channel-app")
        print("[DEBUG CANCEL] 6. Stopping project mock-vendor-api", flush=True)
        pm.stop_project(run.project_id, "mock-vendor-api")
    except Exception as e:  # noqa: BLE001 - process cleanup during cancel is best-effort
        logger.warning(f"Error terminating project processes during cancel: {e}")
    print("[DEBUG CANCEL] 7. Project processes stopped", flush=True)

    # 3. Guard against duplicate stopped messages
    if not already_cancelled:
        save_chat_message(
            db,
            run.project_id,
            "assistant",
            "**Workflow Execution Stopped**: Multi-agent workflow execution was cancelled by user.",
        )
    print("[DEBUG CANCEL] 8. save_chat_message done", flush=True)

    return {
        "status": "CANCELLED",
        "message": "Workflow cancelled successfully.",
        "workflow_run_id": str(run.id),
        "project_id": str(run.project_id),
    }


@router.post("/cancel", status_code=status.HTTP_200_OK)
async def cancel_workflow_for_project(
    project_id: uuid.UUID = Query(...),
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.ARCHITECT, UserRole.DEVELOPER)
    ),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ensure_project_access(db, current_user, project_id)
    run = (
        db.query(WorkflowRunORM)
        .filter_by(project_id=project_id)
        .order_by(WorkflowRunORM.created_at.desc())
        .first()
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No workflow run found for this project.")

    already_cancelled = (run.status == "CANCELLED")
    run.status = "CANCELLED"
    db.commit()

    # 1. Instantly interrupt in-flight asyncio task
    task = ACTIVE_WORKFLOW_TASKS.get(run.id) or ACTIVE_WORKFLOW_TASKS.get(project_id)
    if task and not task.done():
        task.cancel()

    # 2. Terminate background processes via singleton instance
    try:
        from src.infrastructure.execution.process_manager import ProjectProcessManager
        pm = ProjectProcessManager.get_instance()
        pm.stop_project(project_id, "channel-app")
        pm.stop_project(project_id, "mock-vendor-api")
    except Exception as e:  # noqa: BLE001 - process cleanup during cancel is best-effort
        logger.warning(f"Error terminating project processes during cancel: {e}")

    # 3. Guard against duplicate stopped messages
    if not already_cancelled:
        save_chat_message(
            db,
            project_id,
            "assistant",
            "**Workflow Execution Stopped**: Multi-agent workflow execution was cancelled by user.",
        )

    return {
        "status": "CANCELLED",
        "message": "Workflow cancelled successfully.",
        "workflow_run_id": str(run.id),
        "project_id": str(project_id),
    }
