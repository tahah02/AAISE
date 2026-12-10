import json
import logging
import re
from pathlib import Path
from typing import Literal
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
from src.ports.llm_gateway import LLMRequest, ToolDefinition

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


def _extract_json_object(raw: str) -> dict:
    cleaned = clean_markdown_fence(raw).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def _normalize_route_path(raw_path: str) -> str:
    path = raw_path.strip().rstrip(".,;:)`'\"")
    path = re.sub(r"\?.*$", "", path)
    path = re.sub(r"/(?::[A-Za-z_][A-Za-z0-9_]*|\{[^}]+\}|<[^>]+>|\d+)(?=/|$)", "/{param}", path)
    return path.rstrip("/").lower() or "/"


def _extract_http_routes(markdown: str) -> set[tuple[str, str]]:
    pattern = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(?:request\s+to\s+)?[`'\"]?(/api/[A-Za-z0-9_/\-:{}.<>]+)", re.IGNORECASE)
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

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        # Check if existing specifications exist for iterative refinement
        existing_tdd = ""
        existing_tdd_path = Path(context.workspace_path) / "docs" / "TECHNICAL_DESIGN.md"
        if existing_tdd_path.exists():
            try:
                existing_tdd = existing_tdd_path.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"Could not read existing technical design: {e}")

        existing_test_spec = ""
        existing_test_spec_path = Path(context.workspace_path) / "docs" / "XUNIT_TEST_SPEC.md"
        if existing_test_spec_path.exists():
            try:
                existing_test_spec = existing_test_spec_path.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"Could not read existing test spec: {e}")

        conversation_history: list = []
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
            except Exception as e:
                logger.warning(f"Could not load conversation history or original requirement: {e}")

        framework = context.target_framework or "DOTNET_CSHARP"
        is_incremental = context.additional_metadata.get("is_incremental", False)
        subsystem_framework = context.additional_metadata.get("subsystem_framework") or "TYPESCRIPT_NEXTJS"

        # A specification revision request is NEVER an incremental frontend extension
        is_revision = "Human Revision Request" in input_text or "Requested Changes" in input_text
        if is_revision:
            is_incremental = False

        # Pass 1: Generate or incrementally evolve TECHNICAL_DESIGN.md in pure Markdown
        tdd_user_content = input_text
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
        response_tdd = await self.execute_llm(context, messages_tdd, temperature=0.2, max_tokens=16000)
        tech_design = clean_markdown_fence(response_tdd.content)

        # Pass 2: Generate exhaustive XUNIT_TEST_SPEC.md in pure Markdown
        test_user_content = input_text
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
        response_test = await self.execute_llm(context, messages_test, temperature=0.2, max_tokens=16000)
        test_spec = clean_markdown_fence(response_test.content)

        # Pass 3: Automated Spec Critic & conditional 1-shot auto-repair before human approval
        source_requirements = original_req if (original_req and len(original_req) >= len(input_text)) else input_text
        if original_req and input_text and original_req not in input_text and input_text not in original_req:
            source_requirements = f"{original_req}\n\n{input_text}"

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

        execute_file_write(context.workspace_path, tech_path, tech_design)
        execute_file_write(context.workspace_path, test_path, test_spec)

        # Track in database if db session provided
        if self.db:
            for rel_path, ftype in [(tech_path, "TECHNICAL_DESIGN"), (test_path, "TEST_SPECIFICATION")]:
                abs_path = str(Path(context.workspace_path) / rel_path)
                size = len((tech_design if "TECHNICAL" in ftype else test_spec).encode("utf-8"))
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

        return AgentResult(
            success=True,
            summary="Technical Design Document and XUnit Test Specifications generated successfully.",
            artifacts_created=[tech_path, test_path],
            metadata={
                "tech_design_length": len(tech_design),
                "test_spec_length": len(test_spec),
                "target_framework": context.target_framework,
                "spec_review": spec_review.model_dump(),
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
            critic_resp = await self.execute_llm(context, critic_messages, temperature=0.0, max_tokens=2048)
            raw_data = _extract_json_object(critic_resp.content)
            report = SpecReviewReport.model_validate(raw_data)
        except Exception as exc:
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
                    max_tokens=16000,
                )
                repaired = clean_markdown_fence(repair_resp.content).strip()
                if repaired:
                    tech_design = repaired
                    repaired_targets.append("docs/TECHNICAL_DESIGN.md")
            except Exception as exc:
                logger.warning(f"Agent 1 TDD auto-repair failed: {exc}")

        if test_fix:
            try:
                repair_test_prompt = (
                    f"Apply the following targeted audit corrections to docs/XUNIT_TEST_SPEC.md.\n"
                    f"Align 1-to-1 with the corrected Technical Design and output the complete Markdown document only.\n\n"
                    f"### Critical Gaps Identified:\n{gaps_block}\n\n"
                    f"### Surgical Fix Instructions:\n{test_fix}\n\n"
                    f"### Corrected docs/TECHNICAL_DESIGN.md:\n{tech_design[:16000]}\n\n"
                    f"### Current docs/XUNIT_TEST_SPEC.md:\n{test_spec}"
                )
                repair_resp = await self.execute_llm(
                    context,
                    [
                        {"role": "system", "content": prompt_wrapper.get_doc_reviewer_test_system_prompt()},
                        {"role": "user", "content": repair_test_prompt},
                    ],
                    temperature=0.1,
                    max_tokens=16000,
                )
                repaired = clean_markdown_fence(repair_resp.content).strip()
                if repaired:
                    test_spec = repaired
                    repaired_targets.append("docs/XUNIT_TEST_SPEC.md")
            except Exception as exc:
                logger.warning(f"Agent 1 Test Spec auto-repair failed: {exc}")

        if repaired_targets:
            report.auto_repaired = True
            report.repaired_targets = repaired_targets
            report.status = "AUTO_REPAIRED"

        return tech_design, test_spec, report
