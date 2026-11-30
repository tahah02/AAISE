import json
import logging
from pathlib import Path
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
            },
        )
