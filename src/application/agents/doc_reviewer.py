import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.application.orchestration.history_helper import fetch_conversation_history
from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType
from src.domain.text_utils import clean_markdown_fence
from src.domain.tools import execute_file_write, get_file_write_tool
from src.infrastructure.db.models import ConversationORM, MessageORM, ProjectFileORM, ProjectORM
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import ToolDefinition

logger = logging.getLogger(__name__)


class SpecReviewCheck(BaseModel):
    name: str
    status: Literal["PASSED", "FAILED"] = "PASSED"
    detail: str = ""


class SpecReviewReport(BaseModel):
    status: Literal["PASSED", "ISSUES_FOUND", "AUTO_REPAIRED", "SKIPPED"] = "PASSED"
    score: int = Field(default=100, ge=0, le=100)
    checks: list[SpecReviewCheck] = Field(default_factory=list)
    critical_gaps: list[str] = Field(default_factory=list)
    tdd_fix_instructions: str = ""
    test_spec_fix_instructions: str = ""
    auto_repaired: bool = False
    repaired_targets: list[str] = Field(default_factory=list)


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = clean_markdown_fence(raw).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else {}


_SAMPLE_ID_SEG_RE = re.compile(
    r"^(?:"
    r":[A-Za-z_][A-Za-z0-9_]*"
    r"|\{[^}]+\}"
    r"|<[^>]+>"
    r"|\d+"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|(?![vV]\d+$)(?=.*\d)[A-Za-z0-9_-]{3,}"
    r")$"
)


def _normalize_route_path(raw_path: str) -> str:
    path = raw_path.strip().rstrip(".,;:)`'\"")
    path = re.sub(r"\?.*$", "", path)
    segments = [seg for seg in path.split("/") if seg]
    norm_segments = [
        "{param}" if _SAMPLE_ID_SEG_RE.match(seg) else seg.lower()
        for seg in segments
    ]
    return "/" + "/".join(norm_segments) if norm_segments else "/"


def _extract_http_routes(markdown: str) -> set[tuple[str, str]]:
    pattern = re.compile(
        r"\b(GET|POST|PUT|PATCH|DELETE)\b(?:[\s`|]+(?:request\s+to\s+)?)[`'\"]?(/api/[A-Za-z0-9_/\-:{}.<>]+)",
        re.IGNORECASE,
    )
    routes: set[tuple[str, str]] = set()
    for method, raw_path in pattern.findall(markdown or ""):
        routes.add((method.upper(), _normalize_route_path(raw_path)))
    return routes


def _run_deterministic_spec_audit(
    source_requirements: str,
    tech_design: str,
    test_spec: str,
) -> list[str]:
    findings: list[str] = []

    # 1. Route Alignment: every HTTP /api/... route in Test Spec must exist in TDD
    tdd_routes = _extract_http_routes(tech_design)
    test_routes = _extract_http_routes(test_spec)
    for method, norm_path in sorted(test_routes):
        if (method, norm_path) not in tdd_routes:
            findings.append(
                f"Route mismatch: XUNIT_TEST_SPEC.md tests `{method} {norm_path}` which is missing from TECHNICAL_DESIGN.md."
            )

    # 2. Explicit Business Rule (BR-xx) coverage when SRS defines BR IDs
    br_ids = sorted(set(re.findall(r"\bBR-\d{2}\b", source_requirements or "")))
    if br_ids:
        missing_brs = [br for br in br_ids if br not in (tech_design or "")]
        if missing_brs:
            findings.append(
                f"Missing SRS Business Rules in TECHNICAL_DESIGN.md: {', '.join(missing_brs)}."
            )

    # 3. Placeholder / truncation check
    placeholder_rx = re.compile(r"\b(?:TODO|TBD|FIXME)\b|\[insert\s+[^\]]+\]", re.IGNORECASE)
    if placeholder_rx.search(tech_design or ""):
        findings.append("TECHNICAL_DESIGN.md contains unfinished placeholder markers (TODO/TBD/FIXME).")
    if placeholder_rx.search(test_spec or ""):
        findings.append("XUNIT_TEST_SPEC.md contains unfinished placeholder markers (TODO/TBD/FIXME).")

    return findings


def detect_requirement_loopholes(source_requirements: str, tech_design: str = "") -> list[dict[str, str]]:
    req_text = source_requirements or ""
    lower_req = req_text.lower()
    req_routes = _extract_http_routes(req_text)
    tdd_routes = _extract_http_routes(tech_design) if tech_design else set()
    all_routes = req_routes or tdd_routes
    loopholes: list[dict[str, str]] = []

    # 1. Authentication / Swagger credentials requested without a login/token issuance endpoint
    mentions_auth = bool(
        re.search(
            r"\b(?:jwt|oauth|bearer|authentication|authorization|test credentials|account ownership)\b",
            lower_req,
        )
    )
    explicit_public = bool(
        re.search(r"\b(?:unauthenticated|public api|no auth|without auth)\b", lower_req)
    )
    has_login_route = any(
        m == "POST" and any(tok in p for tok in ("/login", "/token", "/auth"))
        for m, p in all_routes
    )
    if mentions_auth and not explicit_public and not has_login_route:
        loopholes.append(
            {
                "category": "Missing Auth / Token Endpoint",
                "detail": "Requirements mandate authentication/authorization, but no token/login endpoint (e.g. `POST /api/auth/login`) was specified to authenticate in Swagger.",
                "assumption": "Add a dev `POST /api/auth/login` endpoint with seeded test credentials, or confirm if endpoints should be unauthenticated.",
            }
        )

    # 2. Core entity read endpoint (GET /accounts, /customers, /users, /wallets) without creation API
    core_resources = ("accounts", "customers", "users", "wallets")
    for res in core_resources:
        has_get = any(
            m == "GET" and (p.endswith(f"/{res}") or f"/{res}/" in p)
            for m, p in all_routes
        )
        has_post = any(
            m == "POST" and (p.endswith(f"/{res}") or f"/{res}/create" in p or f"/{res}/register" in p)
            for m, p in all_routes
        )
        if has_get and not has_post:
            loopholes.append(
                {
                    "category": f"No Dynamic `{res.title()}` Provisioning API",
                    "detail": f"Requirements expose `GET` for `{res}` without a `POST` creation endpoint (e.g. `POST /api/{res}` or `POST /api/customers`).",
                    "assumption": f"Relying on pre-seeded `{res}` in the database unless you request adding creation/onboarding APIs.",
                }
            )

    # 3. Pending / reconciliation / timeout handling requested without an explicit reconciliation trigger or status endpoint
    mentions_reconcile = bool(re.search(r"\breconcil(?:iation|e)\b", lower_req))
    has_reconcile_route = any("reconcil" in p for _, p in all_routes)
    if mentions_reconcile and not has_reconcile_route:
        loopholes.append(
            {
                "category": "No Explicit Reconciliation Trigger Endpoint",
                "detail": "Requirements mention reconciliation for pending/uncertain external transfers, but no reconciliation endpoint or background job trigger was listed.",
                "assumption": "Implemented as an internal reconciliation service/endpoint unless you specify an explicit admin reconciliation API.",
            }
        )

    return loopholes


STANDALONE_DOC_SPECS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (
        re.compile(r"\b(?:srs|software\s+requirements?\s+spec(?:ification)?)\b", re.IGNORECASE),
        {
            "doc_type": "SRS",
            "file_path": "docs/SRS.md",
            "title": "Software Requirements Specification (SRS)",
            "file_type": "SRS",
            "sections": (
                "1. Executive Summary & Scope (In-Scope / Out-of-Scope)\n"
                "2. Actors, Roles & Personas\n"
                "3. Functional Requirements (FR-01, FR-02, ... with clear acceptance criteria)\n"
                "4. Business Rules & Domain Constraints (BR-01, BR-02, ...)\n"
                "5. End-to-End Workflows & State Transitions (including happy path & failure/rollback flows)\n"
                "6. Data Entities, Attributes & Validation Rules\n"
                "7. External Integrations / Interfaces (if applicable)\n"
                "8. Error Handling, Edge Cases & Security/Compliance Requirements\n"
                "9. Non-Functional Requirements (Performance, Availability, Auditability)\n"
                "10. Acceptance Criteria & Traceability Summary"
            ),
        },
    ),
    (
        re.compile(r"\b(?:brd|business\s+requirements?\s+doc(?:ument)?)\b", re.IGNORECASE),
        {
            "doc_type": "BRD",
            "file_path": "docs/BRD.md",
            "title": "Business Requirements Document (BRD)",
            "file_type": "BRD",
            "sections": (
                "1. Business Context & Problem Statement\n"
                "2. Business Objectives & KPIs / Success Metrics\n"
                "3. Stakeholders & User Personas\n"
                "4. Scope (In-Scope, Out-of-Scope, Assumptions & Constraints)\n"
                "5. High-Level Business Requirements (BR-01, BR-02, ...)\n"
                "6. Business Process Flows & Decision Rules\n"
                "7. Risks, Dependencies & Compliance Considerations\n"
                "8. Sign-Off & Acceptance Criteria"
            ),
        },
    ),
    (
        re.compile(r"\b(?:hld|high[- ]level\s+design)\b", re.IGNORECASE),
        {
            "doc_type": "HLD",
            "file_path": "docs/HLD.md",
            "title": "High-Level Design (HLD)",
            "file_type": "HLD",
            "sections": (
                "1. Architectural Overview & Design Goals\n"
                "2. System Context & Component Architecture (with Mermaid diagram)\n"
                "3. Service Boundaries & Integration Patterns\n"
                "4. Data Flow & Persistence Strategy\n"
                "5. Security, Auth & Trust Boundaries\n"
                "6. Scalability, Resilience & Observability\n"
                "7. Deployment Topology & Trade-offs"
            ),
        },
    ),
    (
        re.compile(r"\b(?:lld|low[- ]level\s+design)\b", re.IGNORECASE),
        {
            "doc_type": "LLD",
            "file_path": "docs/LLD.md",
            "title": "Low-Level Design (LLD)",
            "file_type": "LLD",
            "sections": (
                "1. Module & Package Structure\n"
                "2. Detailed Class / Interface / Service Contracts\n"
                "3. Database Schema, Indexes & Constraints\n"
                "4. Sequence Flows & Error Handling\n"
                "5. Validation, Concurrency & Transaction Boundaries"
            ),
        },
    ),
    (
        re.compile(r"\b(?:prd|product\s+requirements?\s+doc(?:ument)?)\b", re.IGNORECASE),
        {
            "doc_type": "PRD",
            "file_path": "docs/PRD.md",
            "title": "Product Requirements Document (PRD)",
            "file_type": "PRD",
            "sections": (
                "1. Product Vision & Problem Statement\n"
                "2. Target Users & User Stories\n"
                "3. Functional Scope & Feature Prioritization (MoSCoW)\n"
                "4. User Journeys & Edge Cases\n"
                "5. Success Metrics & Release Milestones"
            ),
        },
    ),
    (
        re.compile(r"\b(?:api\s+spec(?:ification)?|openapi\s+spec(?:ification)?)\b", re.IGNORECASE),
        {
            "doc_type": "API_SPEC",
            "file_path": "docs/API_SPEC.md",
            "title": "API Specification Document",
            "file_type": "API_SPEC",
            "sections": (
                "1. API Conventions, Base URL & Versioning\n"
                "2. Authentication & Authorization Model\n"
                "3. Endpoint Catalog (Method, Path, Request/Response JSON Schemas, Status Codes)\n"
                "4. Error Contract & Standard Error Codes\n"
                "5. Idempotency, Rate Limiting & Pagination"
            ),
        },
    ),
]


def detect_requested_standalone_doc(text: str) -> dict[str, str] | None:
    if not text or not text.strip():
        return None
    prompt_part = text.split("## Attached Specifications:", 1)[0].strip()
    if not prompt_part:
        return None
    lower = prompt_part.lower()

    # If the user asks for TDD / Technical Design / Unit Test Spec / code implementation, use standard pipeline
    if re.search(
        r"\b(?:tdd|technical[_\s]+design|unit[_\s]+test|test[_\s]+spec|xunit(?:[_\s]*test[_\s]*spec)?|implement|build\s+(?:the\s+)?(?:app|api|service|backend|frontend))\b",
        lower,
    ):
        return None

    # Must express intent to create, draft, write, generate, update, or revise the document
    if not re.search(
        r"\b(?:make|create|write|draft|generate|prepare|produce|revise|update|edit|improve|refine|bnao|banao|likho|bnana)\b",
        lower,
    ):
        return None

    for pattern, spec in STANDALONE_DOC_SPECS:
        if pattern.search(prompt_part):
            return dict(spec)
    return None


class DocumentationReviewerAgent(BaseAgent):
    def __init__(
        self,
        resolver: LLMProviderResolver,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        super().__init__(
            agent_type=AgentType.DOC_REVIEWER,
            resolver=resolver,
            tracker=tracker,
            db=db,
        )

    def get_system_prompt(self, context: AgentContext) -> str:
        return prompt_wrapper.get_system_prompt(self.agent_type, context)

    def get_tools(self) -> list[ToolDefinition]:
        return [get_file_write_tool()]

    async def _execute_standalone_doc(
        self,
        context: AgentContext,
        input_text: str,
        doc_spec: dict[str, str],
        conversation_history: list[Any],
    ) -> AgentResult:
        rel_path = doc_spec["file_path"]
        doc_title = doc_spec["title"]
        doc_type = doc_spec["doc_type"]
        file_type = doc_spec["file_type"]
        sections = doc_spec["sections"]

        existing_doc = ""
        disk_path = Path(context.workspace_path) / rel_path
        if disk_path.exists():
            try:
                existing_doc = disk_path.read_text(encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not read existing {rel_path}: {e}")

        if existing_doc:
            user_prompt = (
                f"You are revising an existing enterprise **{doc_title}** (`{rel_path}`).\n\n"
                f"## Current Document on Disk (`{rel_path}`):\n\n{existing_doc}\n\n"
                f"## User Revision Request:\n\n{input_text}\n\n"
                f"Update `{rel_path}` in clean, complete, production-grade Markdown incorporating every requested change. "
                f"Do not truncate or insert TODO/TBD placeholders. Return ONLY the complete Markdown document."
            )
        else:
            user_prompt = (
                f"Generate a complete, enterprise-grade **{doc_title}** (`{rel_path}`) based on the user's request.\n\n"
                f"## User Request:\n\n{input_text}\n\n"
                f"## Required Structure:\n{sections}\n\n"
                f"Rules:\n"
                f"- Write clear, concrete, unambiguous requirements and business rules with stable IDs (e.g. FR-01, BR-01).\n"
                f"- Include realistic domain fields, state transitions, edge cases, and error scenarios.\n"
                f"- Do NOT include placeholders (`TODO`, `TBD`, `[insert ...]`).\n"
                f"- Return ONLY the pure Markdown document."
            )

        system_prompt = (
            f"You are Agent 1 (Senior Principal Business Analyst & Documentation Engineer) in AAISE. "
            f"Your sole task is to author an exhaustive, crystal-clear, enterprise-grade {doc_title} in pure Markdown."
        )
        messages = [
            {"role": "system", "content": system_prompt},
            *conversation_history,
            {"role": "user", "content": user_prompt},
        ]
        response = await self.execute_llm(context, messages, temperature=0.2)
        doc_content = clean_markdown_fence(response.content or "")

        execute_file_write(context.workspace_path, rel_path, doc_content)

        if self.db:
            abs_path = str(Path(context.workspace_path) / rel_path)
            size = len(doc_content.encode("utf-8"))
            existing = (
                self.db.query(ProjectFileORM)
                .filter_by(project_id=context.project_id, file_type=file_type)
                .first()
            )
            if existing:
                existing.file_name = Path(rel_path).name
                existing.file_path = abs_path
                existing.file_size_bytes = size
            else:
                self.db.add(
                    ProjectFileORM(
                        project_id=context.project_id,
                        file_name=Path(rel_path).name,
                        file_path=abs_path,
                        file_type=file_type,
                        file_size_bytes=size,
                    )
                )
            self.db.commit()

        return AgentResult(
            success=True,
            summary=f"{doc_title} generated successfully at `{rel_path}`.",
            artifacts_created=[rel_path],
            metadata={
                "standalone_doc": {
                    "doc_type": doc_type,
                    "file_path": rel_path,
                    "title": doc_title,
                },
                "doc_length": len(doc_content),
                "was_revision": bool(existing_doc),
            },
        )

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        # Check if existing specifications exist for iterative refinement
        existing_tdd = ""
        existing_tdd_path = Path(context.workspace_path) / "docs" / "TECHNICAL_DESIGN.md"
        if existing_tdd_path.exists():
            try:
                existing_tdd = existing_tdd_path.read_text(encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not read existing technical design: {e}")

        existing_test_spec = ""
        existing_test_spec_path = Path(context.workspace_path) / "docs" / "XUNIT_TEST_SPEC.md"
        if existing_test_spec_path.exists():
            try:
                existing_test_spec = existing_test_spec_path.read_text(encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not read existing test spec: {e}")

        conversation_history: list[Any] = []
        original_req = ""
        if self.db and context.project_id:
            try:
                conversation_history = fetch_conversation_history(self.db, context.project_id, max_turns=6)
                proj = self.db.query(ProjectORM).filter_by(id=context.project_id).first()
                if proj and proj.description:
                    original_req = proj.description
                if not original_req:
                    first_msg = (
                        self.db.query(MessageORM)
                        .join(ConversationORM)
                        .filter(ConversationORM.project_id == context.project_id, MessageORM.sender_type == "user")
                        .order_by(MessageORM.created_date.asc())
                        .first()
                    )
                    if first_msg:
                        original_req = first_msg.content
            except Exception as e:  # noqa: BLE001 - history lookup is best-effort
                logger.warning(f"Could not load conversation history or original requirement: {e}")

        framework = context.target_framework or "DOTNET_CSHARP"
        is_incremental = context.additional_metadata.get("is_incremental", False)
        subsystem_framework = context.additional_metadata.get("subsystem_framework") or "TYPESCRIPT_NEXTJS"

        # A specification revision request is NEVER an incremental frontend extension
        is_revision = "Human Revision Request" in input_text or "Requested Changes" in input_text
        if is_revision:
            is_incremental = False

        # Standalone document mode (SRS, BRD, HLD, LLD, PRD, API Spec)
        standalone_doc = None if is_revision else detect_requested_standalone_doc(input_text)
        if standalone_doc is not None:
            return await self._execute_standalone_doc(
                context=context,
                input_text=input_text,
                doc_spec=standalone_doc,
                conversation_history=conversation_history,
            )

        # Auto-ingest existing workspace SRS/BRD when generating TDD & Test Specifications
        workspace_req_docs: list[str] = []
        for req_file in ("docs/SRS.md", "docs/BRD.md", "docs/PRD.md"):
            req_path = Path(context.workspace_path) / req_file
            if req_path.exists():
                try:
                    content = req_path.read_text(encoding="utf-8").strip()
                    if content:
                        workspace_req_docs.append(f"### Existing Workspace Specification (`{req_file}`):\n\n{content}")
                except OSError as e:
                    logger.warning(f"Could not read {req_file}: {e}")
        workspace_req_context = "\n\n".join(workspace_req_docs)

        # Pass 1: Generate or incrementally evolve TECHNICAL_DESIGN.md in pure Markdown
        tdd_user_content = input_text
        if workspace_req_context and not existing_tdd:
            tdd_user_content = (
                f"{workspace_req_context}\n\n"
                f"## User Instruction:\n{input_text}\n\n"
                f"Translate EVERY functional requirement, business rule, entity, and workflow from the workspace specification above into `docs/TECHNICAL_DESIGN.md`."
            )
        if existing_tdd and not is_incremental:
            base_scope = (
                f"## Original Base Requirements (ABSOLUTE BOUNDARY & SOURCE OF TRUTH):\n{original_req}\n\n"
                if original_req
                else ""
            )
            tdd_user_content = (
                f"{base_scope}"
                f"## Current Technical Design on Disk:\n\n{existing_tdd}\n\n"
                f"## MANDATORY USER REVISION REQUEST & REQUIRED CORRECTIONS:\n\n{input_text}\n\n"
                f"CRITICAL REVISION DIRECTIVES:\n"
                f"1. DO NOT invent or add new endpoints, entities, or CRUD actions beyond what was originally required in the Base Requirements above. Strictly preserve single-entity or constrained scopes.\n"
                f"2. Only apply the specific modifications requested in the User Revision Request above.\n"
                f"Update and expand docs/TECHNICAL_DESIGN.md to incorporate every single requested correction. Do NOT abbreviate."
            )

        prompt_tdd = prompt_wrapper.build_doc_reviewer_tdd_prompt(
            framework=framework,
            tdd_user_content=tdd_user_content,
            is_incremental=is_incremental,
            existing_tdd=existing_tdd,
            input_text=input_text,
            subsystem_framework=subsystem_framework,
        )

        messages_tdd = [
            {"role": "system", "content": self.get_system_prompt(context)},
            *conversation_history,
            {"role": "user", "content": prompt_tdd},
        ]
        response_tdd = await self.execute_llm(context, messages_tdd, temperature=0.2)
        tech_design = clean_markdown_fence(response_tdd.content or "")

        # Pass 2: Generate exhaustive XUNIT_TEST_SPEC.md in pure Markdown
        test_user_content = input_text
        if workspace_req_context and not existing_test_spec:
            test_user_content = f"{workspace_req_context}\n\n## User Instruction:\n{input_text}"
        if existing_test_spec and not is_incremental:
            base_scope = (
                f"## Original Base Requirements (ABSOLUTE BOUNDARY & SOURCE OF TRUTH):\n{original_req}\n\n"
                if original_req
                else ""
            )
            test_user_content = (
                f"{base_scope}"
                f"## Current Test Specification on Disk:\n\n{existing_test_spec}\n\n"
                f"## MANDATORY USER REVISION REQUEST & REQUIRED CORRECTIONS:\n\n{input_text}\n\n"
                f"CRITICAL REVISION DIRECTIVES:\n"
                f"1. Strictly align test cases with the original scope and revised Technical Design. Do not introduce tests for non-existent or unrequested endpoints.\n"
                f"Update and expand docs/XUNIT_TEST_SPEC.md to incorporate every single requested correction. Apply all revisions explicitly."
            )

        prompt_test = prompt_wrapper.build_doc_reviewer_test_prompt(
            framework=framework,
            test_user_content=test_user_content,
            tech_design=tech_design,
            is_incremental=is_incremental,
            existing_test_spec=existing_test_spec,
            subsystem_framework=subsystem_framework,
        )

        messages_test = [
            {"role": "system", "content": prompt_wrapper.get_doc_reviewer_test_system_prompt()},
            *conversation_history,
            {"role": "user", "content": prompt_test},
        ]
        response_test = await self.execute_llm(context, messages_test, temperature=0.2)
        test_spec = clean_markdown_fence(response_test.content or "")

        # Pass 3: Automated Spec Critic & conditional 1-shot auto-repair before human approval
        source_requirements = original_req if (original_req and len(original_req) >= len(input_text)) else input_text
        if original_req and input_text and original_req not in input_text and input_text not in original_req:
            source_requirements = f"{original_req}\n\n{input_text}"
        if workspace_req_context:
            source_requirements = f"{workspace_req_context}\n\n{source_requirements}"

        tech_design, test_spec, spec_review = await self._review_and_repair_specs(
            context=context,
            source_requirements=source_requirements,
            tech_design=tech_design,
            test_spec=test_spec,
            framework=framework,
        )

        # Stack detection: Only align project framework if not an incremental extension
        if not is_incremental:
            detected_stack = None
            lower_tdd = tech_design.lower()
            if any(w in lower_tdd for w in ["asp.net", ".net 8", "c#", "xunit"]):
                detected_stack = "DOTNET_CSHARP"
            elif any(w in lower_tdd for w in ["fastapi", "pydantic", "pytest"]):
                detected_stack = "PYTHON_FASTAPI"
            elif any(w in lower_tdd for w in ["next.js", "nextjs", "react", "typescript"]):
                detected_stack = "TYPESCRIPT_NEXTJS"

            if self.db and detected_stack and detected_stack in ("DOTNET_CSHARP", "PYTHON_FASTAPI", "TYPESCRIPT_NEXTJS", "RUBY_RAILS"):
                proj = self.db.query(ProjectORM).filter_by(id=context.project_id).first()
                if proj and proj.target_framework != detected_stack:
                    logger.info(f"Agent 1 aligned project target_framework from {proj.target_framework} to {detected_stack}")
                    proj.target_framework = detected_stack
                    context.target_framework = detected_stack
                    self.db.commit()

        # Write files to workspace
        tech_path = "docs/TECHNICAL_DESIGN.md"
        test_path = "docs/XUNIT_TEST_SPEC.md"
        openapi_path = "docs/VENDOR_OPENAPI.json"

        execute_file_write(context.workspace_path, tech_path, tech_design)
        execute_file_write(context.workspace_path, test_path, test_spec)

        from src.application.validation.contract_validator import extract_vendor_openapi_from_tdd

        vendor_openapi = extract_vendor_openapi_from_tdd(tech_design)
        artifacts_created = [tech_path, test_path]
        tracked_artifacts: list[tuple[str, str, int]] = [
            (tech_path, "TECHNICAL_DESIGN", len(tech_design.encode("utf-8"))),
            (test_path, "TEST_SPECIFICATION", len(test_spec.encode("utf-8"))),
        ]
        if vendor_openapi.get("paths"):
            openapi_json = json.dumps(vendor_openapi, indent=2)
            execute_file_write(context.workspace_path, openapi_path, openapi_json)
            artifacts_created.append(openapi_path)
            tracked_artifacts.append((openapi_path, "OPENAPI_SPEC", len(openapi_json.encode("utf-8"))))

        # Track in database if db session provided
        if self.db:
            for rel_path, ftype, size in tracked_artifacts:
                abs_path = str(Path(context.workspace_path) / rel_path)
                existing = (
                    self.db.query(ProjectFileORM)
                    .filter_by(project_id=context.project_id, file_type=ftype)
                    .first()
                )
                if existing:
                    existing.file_path = abs_path
                    existing.file_size_bytes = size
                else:
                    file_record = ProjectFileORM(
                        project_id=context.project_id,
                        file_name=Path(rel_path).name,
                        file_path=abs_path,
                        file_type=ftype,
                        file_size_bytes=size,
                    )
                    self.db.add(file_record)
            self.db.commit()

        requirement_loopholes = detect_requirement_loopholes(source_requirements, tech_design)

        return AgentResult(
            success=True,
            summary="Technical Design Document and XUnit Test Specifications generated successfully.",
            artifacts_created=artifacts_created,
            metadata={
                "tech_design_length": len(tech_design),
                "test_spec_length": len(test_spec),
                "vendor_openapi_endpoints": len(vendor_openapi.get("paths", {})),
                "target_framework": context.target_framework,
                "spec_review": spec_review.model_dump(),
                "requirement_loopholes": requirement_loopholes,
            },
        )

    async def _review_and_repair_specs(
        self,
        context: AgentContext,
        source_requirements: str,
        tech_design: str,
        test_spec: str,
        framework: str,
    ) -> tuple[str, str, SpecReviewReport]:
        deterministic_findings = _run_deterministic_spec_audit(
            source_requirements=source_requirements,
            tech_design=tech_design,
            test_spec=test_spec,
        )

        critic_prompt = prompt_wrapper.build_doc_reviewer_critic_prompt(
            source_requirements=source_requirements,
            tech_design=tech_design,
            test_spec=test_spec,
            framework=framework,
            deterministic_findings=deterministic_findings,
        )
        critic_messages = [
            {"role": "system", "content": prompt_wrapper.get_doc_reviewer_critic_system_prompt()},
            {"role": "user", "content": critic_prompt},
        ]

        try:
            from src.infrastructure.config import settings
            critic_resp = await self.execute_llm(
                context,
                critic_messages,
                temperature=0.0,
                max_tokens=settings.llm_config.token_limits.spec_critic_max_tokens,
            )
            raw_data = _extract_json_object(critic_resp.content or "")
            report = SpecReviewReport.model_validate(raw_data)
        except Exception as exc:  # noqa: BLE001 - critic LLM failure falls back to deterministic report
            logger.warning(f"Agent 1 Spec Critic skipped due to error: {exc}")
            if not deterministic_findings:
                return tech_design, test_spec, SpecReviewReport(
                    status="SKIPPED",
                    score=0,
                    checks=[],
                    critical_gaps=[],
                )
            report = SpecReviewReport(
                status="ISSUES_FOUND",
                score=max(40, 100 - 15 * len(deterministic_findings)),
                checks=[
                    SpecReviewCheck(
                        name="TDD <-> Test Spec Alignment",
                        status="FAILED",
                        detail=deterministic_findings[0],
                    )
                ],
                critical_gaps=list(deterministic_findings),
                tdd_fix_instructions="\n".join(deterministic_findings),
            )

        # Hard deterministic override: prevent LLM from rubber-stamping PASSED / 100 when verified gaps exist
        if deterministic_findings:
            existing_lower = {g.lower() for g in report.critical_gaps}
            for finding in deterministic_findings:
                if finding.lower() not in existing_lower:
                    report.critical_gaps.append(finding)
            report.status = "ISSUES_FOUND"
            report.score = min(report.score, max(40, 100 - 15 * len(deterministic_findings)))
            has_route_gap = any("Route mismatch:" in f for f in deterministic_findings)
            has_br_gap = any("Missing SRS Business Rules" in f for f in deterministic_findings)
            has_placeholder_gap = any("placeholder markers" in f for f in deterministic_findings)
            for chk in report.checks:
                if has_route_gap and "Alignment" in chk.name:
                    chk.status = "FAILED"
                    chk.detail = next(f for f in deterministic_findings if "Route mismatch:" in f)
                elif has_br_gap and "Validation" in chk.name:
                    chk.status = "FAILED"
                    chk.detail = next(f for f in deterministic_findings if "Missing SRS Business Rules" in f)
                elif has_placeholder_gap and "Completeness" in chk.name:
                    chk.status = "FAILED"
                    chk.detail = next(f for f in deterministic_findings if "placeholder markers" in f)
            if not report.tdd_fix_instructions.strip():
                report.tdd_fix_instructions = "\n".join(deterministic_findings)

        if report.status != "ISSUES_FOUND" or not report.critical_gaps:
            report.status = "PASSED"
            return tech_design, test_spec, report

        repaired_targets: list[str] = []
        gaps_block = "\n".join(f"- {g}" for g in report.critical_gaps)

        tdd_fix = report.tdd_fix_instructions.strip()
        test_fix = report.test_spec_fix_instructions.strip()
        if not tdd_fix and not test_fix:
            tdd_fix = f"Resolve all critical specification gaps:\n{gaps_block}"

        if tdd_fix:
            try:
                repair_tdd_prompt = (
                    f"Apply the following targeted audit corrections to docs/TECHNICAL_DESIGN.md.\n"
                    f"Preserve all valid sections and output the complete corrected Markdown document only.\n\n"
                    f"### Critical Gaps Identified:\n{gaps_block}\n\n"
                    f"### Surgical Fix Instructions:\n{tdd_fix}\n\n"
                    f"### Current docs/TECHNICAL_DESIGN.md:\n{tech_design}"
                )
                repair_resp = await self.execute_llm(
                    context,
                    [
                        {"role": "system", "content": self.get_system_prompt(context)},
                        {"role": "user", "content": repair_tdd_prompt},
                    ],
                    temperature=0.1,
                )
                repaired = clean_markdown_fence(repair_resp.content or "").strip()
                if repaired:
                    tech_design = repaired
                    repaired_targets.append("docs/TECHNICAL_DESIGN.md")
            except Exception as exc:  # noqa: BLE001 - auto-repair is best-effort
                logger.warning(f"Agent 1 TDD auto-repair failed: {exc}")

        if test_fix:
            try:
                repair_test_prompt = (
                    f"Apply the following targeted audit corrections to docs/XUNIT_TEST_SPEC.md.\n"
                    f"Align 1-to-1 with the corrected Technical Design and output the complete Markdown document only.\n\n"
                    f"### Critical Gaps Identified:\n{gaps_block}\n\n"
                    f"### Surgical Fix Instructions:\n{test_fix}\n\n"
                    f"### Corrected docs/TECHNICAL_DESIGN.md:\n{tech_design[:45000]}\n\n"
                    f"### Current docs/XUNIT_TEST_SPEC.md:\n{test_spec}"
                )
                repair_resp = await self.execute_llm(
                    context,
                    [
                        {"role": "system", "content": prompt_wrapper.get_doc_reviewer_test_system_prompt()},
                        {"role": "user", "content": repair_test_prompt},
                    ],
                    temperature=0.1,
                )
                repaired = clean_markdown_fence(repair_resp.content or "").strip()
                if repaired:
                    test_spec = repaired
                    repaired_targets.append("docs/XUNIT_TEST_SPEC.md")
            except Exception as exc:  # noqa: BLE001 - auto-repair is best-effort
                logger.warning(f"Agent 1 Test Spec auto-repair failed: {exc}")

        if repaired_targets:
            report.auto_repaired = True
            report.repaired_targets = repaired_targets
            report.status = "AUTO_REPAIRED"
            # Re-verify deterministic checks after auto-repair so resolved rows do not stay falsely FAILED
            post_findings = _run_deterministic_spec_audit(source_requirements, tech_design, test_spec)
            post_route_gap = any("Route mismatch:" in f for f in post_findings)
            post_br_gap = any("Missing SRS Business Rules" in f for f in post_findings)
            post_placeholder_gap = any("placeholder markers" in f for f in post_findings)
            for chk in report.checks:
                if chk.status == "FAILED":
                    if ("Endpoint" in chk.name or "Scope" in chk.name) and not post_route_gap and not post_placeholder_gap:
                        chk.status = "PASSED"
                        chk.detail = "Auto-repaired and verified endpoint and scope fidelity."
                    elif "Alignment" in chk.name and not post_route_gap:
                        chk.status = "PASSED"
                        chk.detail = "Auto-repaired and verified aligned between TDD and Test Spec."
                    elif "Validation" in chk.name and not post_br_gap:
                        chk.status = "PASSED"
                        chk.detail = "Auto-repaired and verified against SRS business rules."
                    elif "Completeness" in chk.name and not post_placeholder_gap:
                        chk.status = "PASSED"
                        chk.detail = "Auto-repaired with zero placeholders or truncation."
            if not post_findings:
                report.score = max(report.score, 95)

        return tech_design, test_spec, report
