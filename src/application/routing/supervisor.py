import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, cast

from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.application.guardrails.output_guardrail import OutputGuardrailService
from src.application.orchestration.history_helper import fetch_conversation_history
from src.application.prompt_engine import prompt_wrapper
from src.domain.enums import AgentType
from src.domain.text_utils import extract_json_object, load_existing_codebase_context
from src.domain.workspace_utils import resolve_project_workspace
from src.infrastructure.db.models import AgentExecutionORM, AgentTaskORM, DefectORM, ProjectORM
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.llm_gateway import LLMMessage, LLMRequest, LLMResponse

logger = logging.getLogger(__name__)

_BYPASS_PREFIXES = (
    "specifications approved",
    "mock vendor api approved",
    "channel application implementation approved",
    "qa verification approved",
    "security audit approved",
    "requested changes for",
    "proceed with smart engineering defaults",
)

_MODULAR_PERSONAS: dict[str, tuple[str, str, AgentType]] = {
    "agent1": (
        "Agent 1: Documentation Reviewer & Architect",
        "business analysis, SRS/BRD/HLD/LLD/PRD authoring, TDD & Test Spec design, and requirements gap analysis",
        AgentType.DOC_REVIEWER,
    ),
    "agent2": (
        "Agent 2: Mock Vendor API Developer",
        "building and testing standalone mock third-party vendor APIs (`mock-vendor-api/`) with Swagger and deterministic fixtures",
        AgentType.MOCK_DEVELOPER,
    ),
    "agent3": (
        "Agent 3: Main Coding Agent",
        "implementing and patching application code (`channel-app/`), fixing bugs/QA defects, and verifying builds/unit tests",
        AgentType.MAIN_CODING,
    ),
    "agent4": (
        "Agent 4: Independent Black-Box QA Engineer",
        "independent black-box HTTP contract testing, test plans, and QA defect analysis (STRICTLY NO source code access)",
        AgentType.QA_ENGINEER,
    ),
    "agent5": (
        "Agent 5: Read-Only Security SAST Reviewer",
        "read-only OWASP Top 10 / CWE static security scanning, vulnerability analysis, and remediation guidance (never edits code)",
        AgentType.SECURITY_REVIEWER,
    ),
}


class SupervisorDecision(BaseModel):
    action: Literal[
        "CHAT",
        "START_PIPELINE",
        "FIX_CODE",
        "RUN_QA",
        "RUN_SECURITY",
        "EXECUTE_AGENT",
        "SWITCH_AGENT",
    ] = "CHAT"
    reply: str = ""
    detected_framework: Literal["DOTNET_CSHARP", "PYTHON_FASTAPI", "NEXTJS_TS"] | None = None
    recommended_agent: Literal["agent1", "agent2", "agent3", "agent4", "agent5"] | None = None
    handoff_brief: str = ""
    telemetry: dict[str, Any] | None = None


def is_explicit_gate_button(text: str) -> bool:
    low = (text or "").strip().lower()
    return any(low.startswith(p) for p in _BYPASS_PREFIXES)


def record_conversational_invocation(
    db: Session,
    project_id: uuid.UUID,
    agent_name: str,
    resp: LLMResponse,
) -> dict[str, Any]:
    """Persist conversational Supervisor/Q&A token usage to SQLite so Telemetry Portal stays accurate."""
    tracker = TokenTrackerService(db)
    prompt_toks = resp.usage.prompt_tokens if resp.usage else 0
    comp_toks = resp.usage.completion_tokens if resp.usage else 0
    total_toks = resp.usage.total_tokens if resp.usage else 0
    lat_ms = resp.latency_ms or 500
    lat_sec = round(lat_ms / 1000.0, 1)
    prov_str = resp.provider.value if hasattr(resp.provider, "value") else str(resp.provider)
    is_local = "ollama" in prov_str.lower()
    is_free = is_local or any(p in prov_str.lower() for p in ("gemini", "groq"))
    cost_val = tracker.estimate_cost(prov_str, resp.model, prompt_toks, comp_toks) or 0.0
    cost_lbl = "$0.00 (Local)" if is_local else ("$0.00 (Free Tier)" if is_free else f"${cost_val:.4f}")

    try:
        now = datetime.now(UTC)
        task_orm = AgentTaskORM(
            project_id=project_id,
            agent_name=agent_name,
            task_type="CONVERSATION",
            status="COMPLETED",
        )
        db.add(task_orm)
        db.flush()
        exec_orm = AgentExecutionORM(
            agent_task_id=task_orm.id,
            status="COMPLETED",
            started_at=now,
            finished_at=now,
        )
        db.add(exec_orm)
        db.flush()
        tracker.record_invocation(
            agent_execution_id=exec_orm.id,
            provider=resp.provider,
            model_name=resp.model,
            latency_ms=lat_ms,
            success=True,
            response=resp,
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 - telemetry persistence must not abort supervisor
        logger.warning(f"Could not persist conversational telemetry to DB: {exc}")

    return {
        "totalTokens": total_toks,
        "promptTokens": prompt_toks,
        "completionTokens": comp_toks,
        "latencyMs": lat_ms,
        "latencySec": lat_sec,
        "estimatedCostUsd": cost_val,
        "costLabel": cost_lbl,
        "provider": prov_str,
        "model": resp.model,
        "isFreeTier": is_free,
        "displayBadge": f"{total_toks:,} tokens • {lat_sec}s • {cost_lbl}",
    }


async def evaluate_with_supervisor(
    *,
    user_text: str,
    project: ProjectORM,
    db: Session,
    attached_srs: str = "",
    solo_agent: str | None = None,
    resolver: LLMProviderResolver | None = None,
) -> SupervisorDecision | None:
    """
    Pure LLM-based Conversational Supervisor for Unified & Modular Modes.
    All system prompts are loaded from the compiled prompt vault (`prompt_wrapper`).
    Returns None on LLM error so callers can gracefully fall back.
    """
    proj_ws = resolve_project_workspace(project.id, project_name=project.name, db=db)
    tdd_path = proj_ws / "docs" / "TECHNICAL_DESIGN.md"
    srs_path = proj_ws / "docs" / "SRS.md"
    channel_dir = proj_ws / "channel-app"

    has_tdd = tdd_path.exists()
    has_codebase = channel_dir.exists() and any(
        p.is_file() and p.suffix.lower() in (".cs", ".py", ".ts", ".tsx", ".js")
        for p in channel_dir.rglob("*")
        if ".git" not in p.parts and "obj" not in p.parts and "bin" not in p.parts
    )

    srs_excerpt = (attached_srs or "").strip()
    if not srs_excerpt and srs_path.exists():
        try:
            srs_excerpt = srs_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            logger.debug("Could not read SRS excerpt %s: %s", srs_path, exc)

    tdd_excerpt = ""
    if has_tdd:
        try:
            tdd_excerpt = tdd_path.read_text(encoding="utf-8")[:40000]
        except OSError as exc:
            logger.debug("Could not read TDD excerpt %s: %s", tdd_path, exc)

    # Enforce strict black-box isolation: Agent 4 NEVER receives source code access
    code_excerpt = ""
    if has_codebase and solo_agent != "agent4":
        paths, snap = load_existing_codebase_context(str(channel_dir), max_total_chars=10000, max_file_chars=2000)
        if paths and snap:
            code_excerpt = snap

    open_defects: list[str] = []
    try:
        rows = (
            db.query(DefectORM)
            .filter_by(project_id=project.id, status="OPEN")
            .order_by(DefectORM.created_date.desc())
            .limit(8)
            .all()
        )
        open_defects = [f"- [{r.severity}] {r.description}" for r in rows if getattr(r, "description", None)]
    except Exception as exc:  # noqa: BLE001 - defect context lookup is best-effort
        logger.debug("Could not load open defects for supervisor context: %s", exc)

    conv_history = fetch_conversation_history(db, project.id, max_turns=10, max_content_chars=2000)

    raw_fw = (project.target_framework or "").strip().upper()
    effective_fw_label = (
        raw_fw
        if raw_fw and raw_fw != "UNSPECIFIED" and (has_tdd or has_codebase)
        else "UNSPECIFIED (Supported equally: .NET C#, Python FastAPI, TypeScript/Next.js)"
    )

    workspace_sections = [
        f"Project Name: {project.name}",
        f"Current Target Framework: {effective_fw_label}",
        f"Has Technical Design Document (TDD): {has_tdd}",
        f"Has Generated Codebase (`channel-app/`): {has_codebase}",
        f"Open QA Defects Count: {len(open_defects)}",
    ]
    if srs_excerpt:
        workspace_sections.append(f"### Uploaded SRS / BRD Content:\n{srs_excerpt[:150000]}")
    if tdd_excerpt:
        workspace_sections.append(f"### Existing Technical Design (excerpt):\n{tdd_excerpt}")
    if code_excerpt:
        workspace_sections.append(f"### Existing Codebase (`channel-app/`):\n{code_excerpt}")
    if open_defects:
        workspace_sections.append("### Latest Open QA Defects:\n" + "\n".join(open_defects))

    workspace_context = "\n\n".join(workspace_sections)

    if solo_agent and solo_agent in _MODULAR_PERSONAS:
        role_title, role_scope, resolved_agent_type = _MODULAR_PERSONAS[solo_agent]
        system_prompt = prompt_wrapper.build_supervisor_system_prompt(
            workspace_context=workspace_context,
            solo_agent=solo_agent,
            role_title=role_title,
            role_scope=role_scope,
        )
        telemetry_agent_label = role_title
    else:
        resolved_agent_type = AgentType.DOC_REVIEWER
        system_prompt = prompt_wrapper.build_supervisor_system_prompt(
            workspace_context=workspace_context,
            solo_agent=None,
        )
        telemetry_agent_label = "AAISE Supervisor"

    llm_messages: list[LLMMessage] = [LLMMessage(role="system", content=system_prompt)]
    llm_messages.extend(conv_history)
    llm_messages.append(LLMMessage(role="user", content=user_text))

    try:
        active_resolver = resolver or LLMProviderResolver()
        cfg = active_resolver.resolve_agent_config(
            session=db,
            project_id=project.id,
            agent=resolved_agent_type,
        )
        req = LLMRequest(
            provider=cfg.provider,
            model=cfg.model,
            fallback_provider=cfg.fallback_provider,
            fallback_model=cfg.fallback_model,
            messages=llm_messages,
            temperature=0.2,
            max_tokens=8192,
            response_schema={"type": "object"},
        )
        resp = await cfg.adapter.complete(req)
        parsed = extract_json_object(resp.content or "") or {}
        if not parsed or "action" not in parsed:
            return None

        allowed_actions = (
            ("CHAT", "EXECUTE_AGENT", "SWITCH_AGENT")
            if solo_agent
            else ("CHAT", "START_PIPELINE", "FIX_CODE", "RUN_QA", "RUN_SECURITY")
        )
        raw_action = str(parsed.get("action") or "CHAT").strip().upper()
        if raw_action not in allowed_actions:
            raw_action = "CHAT"
        if raw_action in ("FIX_CODE", "RUN_QA", "RUN_SECURITY") and not has_codebase:
            raw_action = "CHAT"

        raw_fw_dec = parsed.get("detected_framework")
        fw_clean = raw_fw_dec if raw_fw_dec in ("DOTNET_CSHARP", "PYTHON_FASTAPI", "NEXTJS_TS") else None

        raw_rec = str(parsed.get("recommended_agent") or "").strip().lower()
        rec_clean = raw_rec if raw_rec in ("agent1", "agent2", "agent3", "agent4", "agent5") else None

        reply_clean = OutputGuardrailService.format_chat_response(str(parsed.get("reply") or "").strip())
        handoff_clean = str(parsed.get("handoff_brief") or "").strip()

        telemetry = record_conversational_invocation(db, project.id, telemetry_agent_label, resp)

        return SupervisorDecision(
            action=cast(
                Literal[
                    "CHAT",
                    "START_PIPELINE",
                    "FIX_CODE",
                    "RUN_QA",
                    "RUN_SECURITY",
                    "EXECUTE_AGENT",
                    "SWITCH_AGENT",
                ],
                raw_action,
            ),
            reply=reply_clean,
            detected_framework=fw_clean,
            recommended_agent=cast(
                Literal["agent1", "agent2", "agent3", "agent4", "agent5"] | None,
                rec_clean,
            ),
            handoff_brief=handoff_clean,
            telemetry=telemetry,
        )
    except Exception as exc:  # noqa: BLE001 - supervisor falls back to standard router on failure
        logger.warning(f"Conversational supervisor failed, falling back to standard router: {exc}")
        return None
