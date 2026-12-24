from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy.orm import Session

from src.domain.enums import AgentType
from src.domain.workspace_utils import resolve_project_workspace
from src.infrastructure.db.models import ProjectORM
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.ports.llm_gateway import (
    ILLMGateway,
    LLMMessage,
    LLMRequest,
    ToolDefinition,
    ToolParameterSchema,
)

logger = logging.getLogger(__name__)

_IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "bin", "obj", ".pytest_cache"}

TOOL_TO_SOLO_AGENT: dict[str, str | None] = {
    "run_agent1_docs": "agent1",
    "run_agent2_mock_api": "agent2",
    "run_agent3_main_coder": "agent3",
    "run_agent4_qa": "agent4",
    "run_agent5_security": "agent5",
    "run_full_pipeline": None,
}

_VALID_FRAMEWORKS = {
    "DOTNET_CSHARP",
    "PYTHON_FASTAPI",
    "TYPESCRIPT_NEXTJS",
}


@dataclass
class BrainDecision:
    mode: Literal["chat", "dispatch"]
    reply_text: str = ""
    tool_name: str | None = None
    solo_agent: str | None = None
    instructions: str | None = None
    doc_action: str | None = None
    target_framework: str | None = None
    tokens_used: int = 0


def build_agent_tools() -> list[ToolDefinition]:
    framework_schema = {
        "type": "string",
        "enum": ["DOTNET_CSHARP", "PYTHON_FASTAPI", "TYPESCRIPT_NEXTJS"],
        "description": "Target backend/application framework only if the user explicitly specified or confirmed it.",
    }
    return [
        ToolDefinition(
            name="run_agent1_docs",
            description=(
                "Invoke Agent 1 (Documentation Reviewer & Architect) to write or update formal specification "
                "files on disk: docs/SRS.md, docs/TECHNICAL_DESIGN.md, or docs/XUNIT_TEST_SPEC.md. "
                "Use ONLY when the user explicitly asks to create, generate, or revise a spec/SRS/TDD document."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "action": {
                        "type": "string",
                        "enum": ["srs", "tdd", "revise_docs"],
                        "description": "Use 'srs' to generate SRS.md, 'tdd' to generate TECHNICAL_DESIGN.md & XUNIT_TEST_SPEC.md, or 'revise_docs' to update existing docs.",
                    },
                    "instructions": {
                        "type": "string",
                        "description": "Complete, self-contained instructions incorporating ALL user requirements and every decision agreed upon in the conversation.",
                    },
                    "target_framework": framework_schema,
                },
                required=["action", "instructions"],
            ),
        ),
        ToolDefinition(
            name="run_agent2_mock_api",
            description=(
                "Invoke Agent 2 (Mock Vendor API Developer) to generate, update, or verify the standalone "
                "mock-vendor-api repository for third-party/vendor endpoints defined in TECHNICAL_DESIGN.md."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "instructions": {
                        "type": "string",
                        "description": "Self-contained instructions for building or updating the mock vendor API, including all relevant chat decisions.",
                    },
                },
                required=["instructions"],
            ),
        ),
        ToolDefinition(
            name="run_agent3_main_coder",
            description=(
                "Invoke Agent 3 (Main Coding Agent) to implement, modify, or fix the core channel-app "
                "(or frontend) source code in the workspace."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "instructions": {
                        "type": "string",
                        "description": "Self-contained coding or bug-fix instructions incorporating all agreed decisions from chat.",
                    },
                    "target_framework": framework_schema,
                },
                required=["instructions"],
            ),
        ),
        ToolDefinition(
            name="run_agent4_qa",
            description=(
                "Invoke Agent 4 (Independent QA Engineer) to execute automated black-box HTTP contract tests "
                "and unit tests against the generated application."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "instructions": {
                        "type": "string",
                        "description": "QA testing scope or focus instructions.",
                    },
                },
                required=["instructions"],
            ),
        ),
        ToolDefinition(
            name="run_agent5_security",
            description=(
                "Invoke Agent 5 (Security Reviewer) to perform a read-only static AST/SAST security audit "
                "on the generated repositories."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "instructions": {
                        "type": "string",
                        "description": "Security audit scope or focus instructions.",
                    },
                },
                required=["instructions"],
            ),
        ),
        ToolDefinition(
            name="run_full_pipeline",
            description=(
                "Invoke the full end-to-end multi-agent engineering pipeline (Agent 1 -> Agent 2 -> Agent 3 -> Agent 4 -> Agent 5). "
                "Use ONLY when the user explicitly asks to build/implement the entire project end-to-end."
            ),
            parameters=ToolParameterSchema(
                properties={
                    "instructions": {
                        "type": "string",
                        "description": "Complete requirements and all agreed chat decisions to feed into the end-to-end pipeline.",
                    },
                    "target_framework": framework_schema,
                },
                required=["instructions"],
            ),
        ),
    ]


def load_workspace_context(
    project: ProjectORM | None,
    db: Session | None = None,
    attached_context: str | None = None,
) -> dict[str, Any]:
    srs_text = ""
    tdd_text = ""
    file_tree: list[str] = []
    has_code = False

    if project:
        proj_ws = resolve_project_workspace(project.id, project_name=project.name, db=db)
        srs_path = proj_ws / "docs" / "SRS.md"
        tdd_path = proj_ws / "docs" / "TECHNICAL_DESIGN.md"

        if srs_path.exists():
            try:
                srs_text = srs_path.read_text(encoding="utf-8")[:28000]
            except OSError as exc:
                logger.debug("Could not read SRS file %s: %s", srs_path, exc)

        if tdd_path.exists():
            try:
                tdd_text = tdd_path.read_text(encoding="utf-8")[:12000]
            except OSError as exc:
                logger.debug("Could not read TDD file %s: %s", tdd_path, exc)

        if proj_ws.exists():
            for p in sorted(proj_ws.rglob("*")):
                if any(part in _IGNORED_DIRS for part in p.parts):
                    continue
                if p.is_file():
                    rel = p.relative_to(proj_ws).as_posix()
                    file_tree.append(rel)
                    if rel.startswith("channel-app/") and p.name not in {"README.md", ".gitignore"}:
                        has_code = True
                    if len(file_tree) >= 60:
                        break

    if attached_context:
        srs_text = attached_context[:28000]

    return {
        "srs_text": srs_text,
        "tdd_text": tdd_text,
        "file_tree": file_tree,
        "has_code": has_code,
    }


def _normalize_framework(raw: str | None) -> str | None:
    if not raw:
        return None
    upper = raw.strip().upper()
    if upper in _VALID_FRAMEWORKS:
        return upper
    from src.application.routing.intent_classifier import detect_target_framework

    return detect_target_framework(raw)


def _build_system_prompt(
    project: ProjectORM | None,
    ctx: dict[str, Any],
    active_agent: str | None,
    is_document_upload: bool,
) -> str:
    proj_name = project.name if project else "General Workspace"
    proj_fw = project.target_framework if project else "Not confirmed yet"
    files_str = ", ".join(ctx["file_tree"][:40]) if ctx["file_tree"] else "None yet"

    sections = [
        "You are AAISE, a senior AI Software Engineer & Technical Architect assistant (like Claude Code / Codex).",
        "You can converse freely on any topic (software engineering, architecture, requirements analysis, debugging, or general questions) in whatever language the user uses (including English or Roman Urdu).",
        "",
        "### Core Operating Rules (CRITICAL):",
        "1. **Discuss First, Execute Only on Clear User Intent**:",
        "   - If the user is chatting, brainstorming, asking questions, asking for explanations, sharing ideas, discussing trade-offs, or answering your clarifying questions -> reply directly in chat WITHOUT calling any tool.",
        "   - If the user uploads an SRS/BRD/requirements document without explicitly asking to immediately generate code/TDD -> DO NOT call any tool. Instead, thoroughly review the document, identify concrete gaps, ambiguities, missing business rules, auth/security/validation omissions, external vendor dependencies, missing tech stack, and missing architecture pattern details, and ask concise numbered clarifying questions.",
        "   - Call one of the agent tools ONLY when the user clearly wants to generate/revise artifacts, build code, run QA tests, or run a security audit (e.g., 'generate SRS', 'ab TDD bana do', 'build the mock API', 'implement channel-app', 'run QA', 'start building').",
        "2. **Tech Stack & Architecture Confirmation Before TDD or Coding**:",
        "   - Before calling `run_agent1_docs(action='tdd')`, `run_agent3_main_coder`, or `run_full_pipeline` on a brand-new project with no code yet: if the user has NOT explicitly confirmed both their preferred tech stack (e.g., .NET C#, Python FastAPI, or TypeScript/Node.js) AND architecture pattern (e.g., Clean Architecture, Layered N-Tier, Hexagonal/Ports & Adapters, Modular Monolith, or Vertical Slice) anywhere in the chat or document, DO NOT call the tool yet — ask them conversationally first and include both `Stack` and `Architecture` rows in your editable defaults table.",
        "   - For standalone SRS/BRD/PRD creation (`action='srs'`), tech stack and architecture are NOT required.",
        "3. **Carry All Chat Decisions into Tool Instructions**:",
        "   - Whenever you invoke a tool, write rich, self-contained `instructions` that include EVERY requirement, gap resolution, and preference agreed upon across the entire conversation so the specialized agent executes with full context.",
        "4. **Honesty & Clarity**:",
        "   - Never claim you modified files or ran tests unless you actually invoke the corresponding tool.",
        "   - Keep conversational replies crisp, structured, and helpful.",
        "",
        "### Current Project Context:",
        f"- Project: `{proj_name}`",
        f"- Stored Framework Setting: `{proj_fw}` (has_existing_code={ctx['has_code']})",
        f"- Active UI Agent Selection: `{active_agent or 'Auto / All Agents'}`",
        f"- Workspace Files: {files_str}",
    ]

    if is_document_upload:
        sections.append(
            "- Event: The user just uploaded/attached a document. Unless they explicitly instructed you to immediately build or generate TDD/code right now, perform a thorough Gap & Ambiguity Analysis and ask clarifying questions before calling any tool."
        )

    if ctx["srs_text"]:
        sections.append(f"\n### Current SRS / Attached Document:\n{ctx['srs_text']}")

    if ctx["tdd_text"]:
        sections.append(f"\n### Current Technical Design Document (TDD):\n{ctx['tdd_text']}")

    return "\n".join(sections)


class ConversationalBrain:
    def __init__(
        self,
        resolver: LLMProviderResolver | None = None,
        adapter_override: ILLMGateway | None = None,
    ) -> None:
        self.resolver = resolver or LLMProviderResolver()
        self.adapter_override = adapter_override

    async def evaluate(
        self,
        user_text: str,
        project: ProjectORM | None,
        db: Session | None = None,
        attached_context: str | None = None,
        active_agent: str | None = None,
        is_document_upload: bool = False,
        conversation_history: list[LLMMessage] | None = None,
    ) -> BrainDecision:
        ctx = load_workspace_context(project, db=db, attached_context=attached_context)
        system_prompt = _build_system_prompt(
            project=project,
            ctx=ctx,
            active_agent=active_agent,
            is_document_upload=is_document_upload,
        )

        history: list[LLMMessage] = list(conversation_history or [])
        if not history and db is not None and project is not None:
            from src.application.orchestration.history_helper import fetch_conversation_history

            try:
                history = fetch_conversation_history(db, project.id, max_turns=16, max_content_chars=2500)
            except Exception as exc:  # noqa: BLE001 - history fetch is best-effort
                logger.warning(f"Failed to fetch conversation history for ConversationalBrain: {exc}")

        messages: list[LLMMessage] = [LLMMessage(role="system", content=system_prompt)]
        messages.extend(history)
        messages.append(LLMMessage(role="user", content=user_text))

        tools = build_agent_tools()
        resolved = self.resolver.resolve_agent_config(db, project.id if project else None, AgentType.DOC_REVIEWER)
        adapter = self.adapter_override or resolved.adapter

        req = LLMRequest(
            provider=resolved.provider,
            model=resolved.model,
            messages=messages,
            tools=tools,
            temperature=0.3,
            max_tokens=4096,
            agent_key="AGENT_1",
        )

        try:
            resp = await adapter.complete(req)
        except Exception as primary_exc:
            if resolved.fallback_adapter and resolved.fallback_provider and resolved.fallback_model and not self.adapter_override:
                logger.warning(
                    f"ConversationalBrain primary model ({resolved.provider.value}/{resolved.model}) failed: {primary_exc}. "
                    f"Falling back to {resolved.fallback_provider.value}/{resolved.fallback_model}."
                )
                fallback_req = req.model_copy(
                    update={"provider": resolved.fallback_provider, "model": resolved.fallback_model}
                )
                resp = await resolved.fallback_adapter.complete(fallback_req)
            else:
                raise

        tokens_used = resp.usage.total_tokens if resp.usage else 0

        if resp.tool_calls:
            tc = resp.tool_calls[0]
            args = tc.arguments or {}
            tool_name = tc.name
            if tool_name in TOOL_TO_SOLO_AGENT:
                instructions = str(args.get("instructions") or user_text).strip()
                doc_action = str(args.get("action")).strip().lower() if args.get("action") else None
                target_fw = _normalize_framework(args.get("target_framework"))
                return BrainDecision(
                    mode="dispatch",
                    reply_text=(resp.content or "").strip(),
                    tool_name=tool_name,
                    solo_agent=TOOL_TO_SOLO_AGENT[tool_name],
                    instructions=instructions,
                    doc_action=doc_action,
                    target_framework=target_fw,
                    tokens_used=tokens_used,
                )

        return BrainDecision(
            mode="chat",
            reply_text=(resp.content or "How can I help you with your project?").strip(),
            tokens_used=tokens_used,
        )
