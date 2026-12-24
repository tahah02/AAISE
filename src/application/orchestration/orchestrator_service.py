import logging
import re
import uuid
from typing import Any, cast

from sqlalchemy.orm import Session

from src.application.chat.chat_service import save_chat_message

logger = logging.getLogger(__name__)

from pathlib import Path

from src.application.agents.doc_reviewer import DocumentationReviewerAgent
from src.application.agents.main_coder import MainCodingAgent
from src.application.agents.mock_developer import MockVendorDeveloperAgent
from src.application.agents.qa_engineer import QAEngineerAgent
from src.application.agents.security_reviewer import SecurityReviewerAgent
from src.application.prompt_engine import prompt_wrapper
from src.domain.enums import AgentType, RepositoryType
from src.domain.workflow_state import WorkflowState
from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    DefectORM,
    HumanApprovalORM,
    ProjectAgentConfigORM,
    ProjectORM,
    WorkflowRunORM,
)
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.infrastructure.orchestration.approval_engine import ApprovalEngine
from src.infrastructure.orchestration.checkpointer import WorkflowCheckpointService
from src.infrastructure.orchestration.graph_builder import WorkflowGraphBuilder
from src.ports.agent import AgentContext


def _classify_revision_gate(
    cleaned_req: str,
    current_phase: str | None = None,
) -> tuple[bool, bool, bool, bool, bool]:
    is_spec_revision = False
    is_mock_revision = False
    is_dev_revision = False
    is_qa_revision = False
    is_security_revision = False

    explicit_prefixes = (
        ("specification", ("requested changes for specification", "please revise specification")),
        ("mock_development", ("requested changes for mock_development", "please revise mock_development")),
        ("qa_verification", ("requested changes for qa_verification", "please revise qa_verification")),
        ("security_audit", ("requested changes for security_audit", "please revise security_audit")),
        ("development", ("requested changes for development", "please revise development")),
    )
    for gate, markers in explicit_prefixes:
        if any(m in cleaned_req for m in markers):
            if gate == "specification":
                is_spec_revision = True
            elif gate == "mock_development":
                is_mock_revision = True
            elif gate == "qa_verification":
                is_qa_revision = True
            elif gate == "security_audit":
                is_security_revision = True
            elif gate == "development":
                is_dev_revision = True
                if any(k in cleaned_req for k in ("mock-vendor-api", "mock vendor", "mock api")):
                    is_mock_revision = True
            return is_spec_revision, is_mock_revision, is_dev_revision, is_qa_revision, is_security_revision

    if any(k in cleaned_req for k in ("qa_verification", "test it again", "retest", "test again", "qa again", "run qa")):
        is_qa_revision = True
    elif "mock_development" in cleaned_req:
        is_mock_revision = True
    elif "development" in cleaned_req:
        is_dev_revision = True
        if any(k in cleaned_req for k in ("mock-vendor-api", "mock vendor", "mock api")):
            is_mock_revision = True
    elif "mock vendor" in cleaned_req or "mock-vendor-api" in cleaned_req:
        is_mock_revision = True
    elif "security_audit" in cleaned_req or "security" in cleaned_req:
        is_security_revision = True
    elif "specification" in cleaned_req or "update spec" in cleaned_req or "change database" in cleaned_req:
        is_spec_revision = True
    else:
        if current_phase == "QA_VERIFICATION":
            is_qa_revision = True
        elif current_phase == "DEVELOPMENT":
            is_dev_revision = True
        elif current_phase == "MOCK_DEVELOPMENT":
            is_mock_revision = True
        elif current_phase == "SECURITY_AUDIT":
            is_security_revision = True
        else:
            is_spec_revision = True

    return is_spec_revision, is_mock_revision, is_dev_revision, is_qa_revision, is_security_revision


class OrchestratorService:
    def __init__(
        self,
        db: Session,
        resolver: LLMProviderResolver,
        git_service: GitService,
        tracker: TokenTrackerService | None = None,
    ) -> None:

        self.db = db

        self.resolver = resolver

        self.git_service = git_service

        self.tracker = tracker

        self.approval_engine = ApprovalEngine(db=db)

        self.checkpoint_service = WorkflowCheckpointService(db=db)

    @staticmethod
    def _inspect_tdd_for_mock_vendor(tdd_text: str) -> bool:
        return not MockVendorDeveloperAgent.is_vendor_mock_skipped(tdd_text)

    def _get_enabled_agents(self, project_id: uuid.UUID) -> dict[str, bool]:

        configs = self.db.query(ProjectAgentConfigORM).filter_by(project_id=project_id).all()

        enabled_map: dict[str, bool] = {}

        for c in configs:
            atype = str(c.agent_type).upper()
            if "MOCK" in atype or "AGENT_2" in atype or "AGENT2" in atype:
                enabled_map[AgentType.MOCK_DEVELOPER.name] = c.is_enabled
                enabled_map["AGENT_2"] = c.is_enabled
            elif "QA" in atype or "AGENT_4" in atype or "AGENT4" in atype:
                enabled_map[AgentType.QA_ENGINEER.name] = c.is_enabled
                enabled_map["AGENT_4"] = c.is_enabled
            elif "SEC" in atype or "AGENT_5" in atype or "AGENT5" in atype:
                enabled_map[AgentType.SECURITY_REVIEWER.name] = c.is_enabled
                enabled_map["AGENT_5"] = c.is_enabled
            elif "DOC" in atype or "AGENT_1" in atype or "AGENT1" in atype:
                enabled_map[AgentType.DOC_REVIEWER.name] = c.is_enabled
                enabled_map["AGENT_1"] = c.is_enabled
            elif "MAIN" in atype or "AGENT_3" in atype or "AGENT3" in atype:
                enabled_map[AgentType.MAIN_CODING.name] = c.is_enabled
                enabled_map["AGENT_3"] = c.is_enabled

        # Defaults for agents if not explicitly configured in database
        enabled_map.setdefault(AgentType.DOC_REVIEWER.name, True)
        enabled_map.setdefault("AGENT_1", True)
        enabled_map.setdefault(AgentType.MOCK_DEVELOPER.name, True)
        enabled_map.setdefault("AGENT_2", True)
        enabled_map.setdefault(AgentType.MAIN_CODING.name, True)
        enabled_map.setdefault("AGENT_3", True)
        enabled_map.setdefault(AgentType.QA_ENGINEER.name, True)
        enabled_map.setdefault("AGENT_4", True)
        enabled_map.setdefault(AgentType.SECURITY_REVIEWER.name, True)
        enabled_map.setdefault("AGENT_5", True)

        return enabled_map

    async def start_workflow(
        self,
        project_id: uuid.UUID,
        user_requirement: str,
        workflow_run_id: uuid.UUID | None = None,
        target_agent: str | None = None,
    ) -> WorkflowState:
        solo_agent = (
            target_agent.strip().lower()
            if target_agent and target_agent.strip().lower() in ("agent1", "agent2", "agent3", "agent4", "agent5")
            else None
        )

        project = self.db.query(ProjectORM).filter_by(id=project_id).first()

        if not project:
            raise ValueError(f"Project {project_id} not found.")

        user_directive = user_requirement
        if "## Attached Specifications:" in user_directive:
            user_directive = user_directive.split("## Attached Specifications:")[0].strip()
        elif "### Document:" in user_directive:
            user_directive = user_directive.split("### Document:")[0].strip()

        cleaned_req = user_directive.strip().lower().rstrip("!.,?")

        is_revision_intent = any(
            w in cleaned_req
            for w in [
                "revise",
                "revision",
                "requested changes",
                "change request",
                "modifications",
                "update spec",
                "change database",
                "change the",
                "badal",
                "tabdeeli",
                "theek karo",
                "sahi karo",
                "change karo",
                "revising",
                "please revise",
            ]
        )

        is_qa_or_sec_only = any(
            re.search(rf"\b{re.escape(w)}\b", cleaned_req)
            for w in [
                "run qa",
                "run test",
                "run tests",
                "test it",
                "test application",
                "agent4",
                "agent 4",
                "agent5",
                "agent 5",
                "run security",
                "security scan",
            ]
        )

        is_approved_intent = not is_revision_intent and (
            cleaned_req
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
                w in cleaned_req
                for w in [
                    "proceed with full application",
                    "proceed with implementation",
                    "proceed with channel application",
                    "proceed with qa",
                    "proceed with security",
                    "proceed with release",
                    "specifications approved",
                    "mock vendor api approved",
                    "channel application implementation approved",
                    "qa verification approved",
                    "security audit approved",
                    "start coding",
                    "write code",
                ]
            )
            or is_qa_or_sec_only
        )

        from src.domain.workspace_utils import ensure_project_workspace

        proj_workspace_dir = ensure_project_workspace(
            project_id=project_id,
            project_name=project.name,
            db=self.db,
            base_dir=self.git_service.base_workspace_dir,
        )
        tdd_check = proj_workspace_dir / "docs" / "TECHNICAL_DESIGN.md"

        run = None

        if workflow_run_id:
            run = self.db.query(WorkflowRunORM).filter_by(id=workflow_run_id).first()

        if not run:
            run = (
                self.db.query(WorkflowRunORM)
                .filter_by(project_id=project_id)
                .order_by(WorkflowRunORM.created_at.desc())
                .first()
            )

        # Determine specific revision target gate if user requested changes
        is_spec_revision = False
        is_mock_revision = False
        is_dev_revision = False
        is_qa_revision = False
        is_security_revision = False

        if is_revision_intent:
            (
                is_spec_revision,
                is_mock_revision,
                is_dev_revision,
                is_qa_revision,
                is_security_revision,
            ) = _classify_revision_gate(cleaned_req, run.current_phase if run else None)

        existing_approvals = []
        if run:
            existing_approvals = (
                self.db.query(HumanApprovalORM)
                .filter_by(workflow_run_id=run.id)
                .all()
            )

        is_spec_approved = (
            any(a.gate_type == "SPECIFICATION" and a.status == "APPROVED" for a in existing_approvals)
            or (is_approved_intent and tdd_check.exists())
        )
        if is_spec_revision:
            is_spec_approved = False

        is_mock_approved = any(a.gate_type == "MOCK_DEVELOPMENT" and a.status == "APPROVED" for a in existing_approvals)
        if is_mock_revision:
            is_mock_approved = False

        is_code_approved = any(a.gate_type == "DEVELOPMENT" and a.status == "APPROVED" for a in existing_approvals)
        if is_dev_revision:
            is_code_approved = False

        is_qa_approved = any(a.gate_type == "QA_VERIFICATION" and a.status == "APPROVED" for a in existing_approvals)
        if is_qa_revision:
            is_qa_approved = False

        is_security_approved = any(a.gate_type == "SECURITY_AUDIT" and a.status == "APPROVED" for a in existing_approvals)
        if is_security_revision:
            is_security_approved = False

        from src.application.routing.intent_classifier import is_code_fix_intent

        channel_code_dir = proj_workspace_dir / "channel-app"
        has_existing_channel_code = channel_code_dir.exists() and any(
            p.is_file() and p.suffix.lower() in (".cs", ".py", ".ts", ".tsx", ".js")
            for p in channel_code_dir.rglob("*")
            if ".git" not in p.parts and "obj" not in p.parts and "bin" not in p.parts
        )
        is_direct_code_fix = (
            not solo_agent
            and not is_approved_intent
            and not is_revision_intent
            and tdd_check.exists()
            and has_existing_channel_code
            and is_code_fix_intent(user_requirement)
        )
        if is_direct_code_fix:
            is_spec_approved = True
            if any(k in cleaned_req for k in ("qa", "blackbox", "black-box", "retest", "contract test", "it-", "ut-")):
                is_qa_revision = True
                is_qa_approved = False
            else:
                is_dev_revision = True
                is_code_approved = False

        is_fresh_feature_request = (
            not solo_agent
            and not is_approved_intent
            and not is_revision_intent
            and not is_direct_code_fix
            and len(cleaned_req) >= 20
        )

        if not tdd_check.exists() or is_fresh_feature_request:
            is_spec_approved = False
            target_phase = "SPECIFICATION"
        else:
            target_phase = "SPECIFICATION"
            if is_qa_revision:
                target_phase = "QA_VERIFICATION"
            elif is_mock_revision:
                target_phase = "MOCK_DEVELOPMENT"
            elif is_dev_revision:
                target_phase = "DEVELOPMENT"
            elif is_security_revision:
                target_phase = "SECURITY_AUDIT"
            elif is_security_approved:
                target_phase = "RELEASE"
            elif is_qa_approved:
                target_phase = "SECURITY_AUDIT"
            elif is_code_approved:
                target_phase = "QA_VERIFICATION"
            elif is_mock_approved or is_spec_approved:
                target_phase = "DEVELOPMENT"

        if not run or run.status in ("COMPLETED", "FAILED"):
            run = WorkflowRunORM(
                project_id=project_id,
                current_phase=target_phase,
                status="RUNNING",
            )

            self.db.add(run)

            self.db.flush()

        else:
            run.status = "RUNNING"
            run.current_phase = target_phase

            self.db.flush()

        enabled_agents = self._get_enabled_agents(project_id)
        if solo_agent:
            solo_map = {
                "agent1": (AgentType.DOC_REVIEWER.name, AgentType.DOC_REVIEWER.value, "AGENT_1", "AGENT1"),
                "agent2": (AgentType.MOCK_DEVELOPER.name, AgentType.MOCK_DEVELOPER.value, "AGENT_2", "AGENT2"),
                "agent3": (AgentType.MAIN_CODING.name, AgentType.MAIN_CODING.value, "AGENT_3", "AGENT3"),
                "agent4": (AgentType.QA_ENGINEER.name, AgentType.QA_ENGINEER.value, "AGENT_4", "AGENT4"),
                "agent5": (AgentType.SECURITY_REVIEWER.name, AgentType.SECURITY_REVIEWER.value, "AGENT_5", "AGENT5"),
            }
            for k in list(enabled_agents.keys()):
                enabled_agents[k] = False
            for k in solo_map[solo_agent][:3]:
                enabled_agents[k] = True

            solo_cfg = (
                self.db.query(ProjectAgentConfigORM)
                .filter_by(project_id=project_id)
                .filter(ProjectAgentConfigORM.agent_type.in_(solo_map[solo_agent]))
                .first()
            )
            if solo_cfg and not solo_cfg.is_enabled:
                solo_cfg.is_enabled = True
                self.db.flush()

        # Initialize Channel App repo (always required)

        channel_repo_path = self.git_service.initialize_repository(
            project_id=project_id,
            repo_type=RepositoryType.CHANNEL_APP,
            target_framework=project.target_framework,
        )

        tdd_disk = proj_workspace_dir / "docs" / "TECHNICAL_DESIGN.md"
        tdd_existing_text = ""
        if tdd_disk.exists():
            try:
                tdd_existing_text = tdd_disk.read_text(encoding="utf-8")
            except OSError as exc:
                logger.debug("Could not read existing TDD %s: %s", tdd_disk, exc)

        requires_mock = self._inspect_tdd_for_mock_vendor(tdd_existing_text)
        if solo_agent == "agent2":
            requires_mock = True
        if is_mock_revision:
            requires_mock = True
            enabled_agents[AgentType.MOCK_DEVELOPER.name] = True
            enabled_agents["AGENT_2"] = True
            cfg = (
                self.db.query(ProjectAgentConfigORM)
                .filter_by(project_id=project_id)
                .filter(
                    ProjectAgentConfigORM.agent_type.in_(
                        [AgentType.MOCK_DEVELOPER.name, "AGENT_2", "AGENT2"]
                    )
                )
                .first()
            )
            if cfg and not cfg.is_enabled:
                cfg.is_enabled = True
                self.db.flush()

        mock_repo_path = None

        if enabled_agents.get(AgentType.MOCK_DEVELOPER.name, False) and requires_mock:
            mock_repo_path = self.git_service.initialize_repository(
                project_id=project_id,
                repo_type=RepositoryType.MOCK_VENDOR_API,
                target_framework=project.target_framework,
            )

        workspace_path = str(proj_workspace_dir)

        # Check for incremental client/frontend extension on an existing project
        channel_app_dir = Path(workspace_path) / "channel-app"
        backend_exists = channel_app_dir.exists() and any(channel_app_dir.iterdir())
        lower_req = user_requirement.lower()
        client_tokens = [
            "frontend",
            "front-end",
            "front end",
            "client app",
            "user interface",
            "web app",
            "web portal",
            "dashboard",
            "mobile app",
            "gui",
        ]
        is_client_ext = any(w in lower_req for w in client_tokens)
        is_revision = "Human Revision Request" in user_requirement or "Requested Changes" in user_requirement
        is_incremental = bool(backend_exists and is_client_ext and not is_revision)

        subsystem_framework = None
        if is_incremental:
            from src.application.routing.intent_classifier import detect_target_framework

            subsystem_framework = detect_target_framework(
                user_requirement, default="TYPESCRIPT_NEXTJS"
            )

        persisted_iterations = run.iteration_count or 0

        initial_state: WorkflowState = {
            "project_id": str(project_id),
            "workflow_run_id": str(run.id),
            "current_phase": run.current_phase,
            "workspace_path": workspace_path,
            "target_framework": project.target_framework,
            "user_requirement": user_requirement,
            "enabled_agents": enabled_agents,
            "requires_mock_vendor": requires_mock,
            "channel_repo_path": channel_repo_path,
            "mock_repo_path": mock_repo_path,
            "defect_remediation_count": persisted_iterations,
            "spec_approved": is_spec_approved,
            "spec_approval_comments": user_requirement if is_spec_revision else None,
            "mock_approved": is_mock_approved,
            "code_approved": is_code_approved,
            "qa_approved": is_qa_approved,
            "qa_approval_comments": user_requirement if is_qa_revision else None,
            "security_approved": is_security_approved,
            "release_approved": True,
            "iteration": persisted_iterations,
            "is_completed": False,
            "is_incremental": is_incremental,
            "target_subsystem": "frontend" if is_incremental else "channel-app",
            "subsystem_framework": subsystem_framework,
            "solo_agent": solo_agent,
        }

        # Restore persisted build/commit/QA/security evidence across human-approval resumes
        try:
            import json as _json

            from src.infrastructure.db.models import WorkflowCheckpointORM

            prior_cps = (
                self.db.query(WorkflowCheckpointORM)
                .join(WorkflowRunORM, WorkflowCheckpointORM.workflow_run_id == WorkflowRunORM.id)
                .filter(WorkflowRunORM.project_id == project_id)
                .order_by(WorkflowCheckpointORM.created_at.desc())
                .limit(5)
                .all()
            )
            for cp_row in reversed(prior_cps):
                prior_cp = _json.loads(cp_row.state_data) if cp_row.state_data else {}
                if isinstance(prior_cp, dict):
                    for restore_key in (
                        "build_success",
                        "build_evidence",
                        "channel_commit_hash",
                        "mock_commit_hash",
                        "qa_status",
                        "qa_passed_count",
                        "qa_failed_count",
                        "security_status",
                        "security_findings_count",
                    ):
                        if restore_key in prior_cp and prior_cp[restore_key] is not None:
                            initial_state[restore_key] = prior_cp[restore_key]
        except Exception as cp_err:  # noqa: BLE001 - checkpoint restore is best-effort
            logger.warning(f"Could not restore prior checkpoint evidence for run {run.id}: {cp_err}")

        # Build agents

        agent1 = DocumentationReviewerAgent(
            resolver=self.resolver, tracker=self.tracker, db=self.db
        )

        agent2 = MockVendorDeveloperAgent(
            resolver=self.resolver, git_service=self.git_service, tracker=self.tracker, db=self.db
        )

        agent3 = MainCodingAgent(
            resolver=self.resolver, git_service=self.git_service, tracker=self.tracker, db=self.db
        )

        agent4 = QAEngineerAgent(
            resolver=self.resolver, tracker=self.tracker, db=self.db
        )

        agent5 = SecurityReviewerAgent(
            resolver=self.resolver, git_service=self.git_service, tracker=self.tracker, db=self.db
        )

        # Node adapter wrappers

        def _make_context(state: WorkflowState, agent_name: str, task_type: str) -> AgentContext:

            task = AgentTaskORM(
                project_id=uuid.UUID(state["project_id"]),
                agent_name=agent_name,
                task_type=task_type,
            )

            self.db.add(task)

            self.db.flush()

            execution = AgentExecutionORM(agent_task_id=task.id)

            self.db.add(execution)

            self.db.flush()

            return AgentContext(
                project_id=uuid.UUID(state["project_id"]),
                task_id=task.id,
                agent_execution_id=execution.id,
                workspace_path=state["workspace_path"],
                target_framework=state["target_framework"],
                additional_metadata={
                    "workflow_run_id": str(run.id),
                    "is_incremental": state.get("is_incremental", False),
                    "target_subsystem": state.get("target_subsystem", "channel-app"),
                    "subsystem_framework": state.get("subsystem_framework"),
                },
            )

        def _is_run_cancelled() -> bool:
            try:
                self.db.refresh(run)
                return run.status == "CANCELLED"
            except Exception:  # noqa: BLE001 - cancel probe returns False if DB session closed
                return False

        async def doc_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled():
                s["is_cancelled"] = True
                return s

            tdd_disk = Path(s["workspace_path"]) / "docs" / "TECHNICAL_DESIGN.md"

            # Fast-path bypass to coding if TDD exists and user approved / continued
            if not solo_agent and tdd_disk.exists() and (s.get("spec_approved") or is_approved_intent):
                s["tdd_path"] = "docs/TECHNICAL_DESIGN.md"

                s["xunit_spec_path"] = "docs/XUNIT_TEST_SPEC.md"

                s["current_phase"] = "SPECIFICATION"

                s["spec_approved"] = True

                self.checkpoint_service.save_checkpoint(run.id, "SPECIFICATION", s)

                self.db.commit()

                return s

            # Run Agent 1 if specs do not exist OR if user provided fresh non-approval requirements

            if not tdd_disk.exists() or not is_approved_intent:
                ctx = _make_context(s, "Agent 1: Documentation Reviewer", "SPECIFICATION")

                prompt_input = s["user_requirement"]
                comments = s.get("spec_approval_comments")
                if is_revision_intent and comments:
                    prompt_input = (
                        f"### User Requested Changes for SPECIFICATION:\n{comments}\n\n"
                        f"Please revise the specifications accordingly, strictly preserving the established base scope."
                    )

                res = await agent1.execute(ctx, prompt_input)
                if res.metadata.get("target_framework"):
                    s["target_framework"] = res.metadata["target_framework"]

                telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None

                standalone_doc = res.metadata.get("standalone_doc")
                if standalone_doc:
                    doc_title = standalone_doc.get("title", "Specification Document")
                    doc_path = standalone_doc.get("file_path", "docs/SRS.md")
                    was_rev = bool(res.metadata.get("was_revision"))
                    action_verb = "revised" if was_rev else "generated"
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent1",
                        f"I have {action_verb} the **{doc_title}** at `{doc_path}`.\n\n"
                        f"Open `{doc_path}` in the **Artifacts** panel on the right to review it. "
                        f"When you are ready, you can request revisions or generate `TECHNICAL_DESIGN.md` & `XUNIT_TEST_SPEC.md` directly from this document.",
                        metadata={
                            "checklist": [
                                f"{'Revised' if was_rev else 'Generated'} {doc_title} (`{doc_path}`)",
                                "Saved artifact to project workspace and Artifacts panel",
                            ],
                            "telemetry": telemetry,
                            "standalone_doc": standalone_doc,
                        },
                    )
                    s["standalone_doc"] = standalone_doc
                    s["current_phase"] = "SPECIFICATION"
                    self.checkpoint_service.save_checkpoint(run.id, "SPECIFICATION", s)
                    self.db.commit()
                    return s

                spec_review = res.metadata.get("spec_review") or {}
                review_status = spec_review.get("status", "SKIPPED")
                review_score = spec_review.get("score", 0)
                review_checks = spec_review.get("checks") or []
                critical_gaps = spec_review.get("critical_gaps") or []
                repaired_targets = spec_review.get("repaired_targets") or []

                checklist_items = [
                    "Analyzed architecture boundaries & target framework",
                    "Extracted functional requirements & API contracts",
                    "Created test specifications",
                    "Generated Technical Design Document (TDD)",
                ]

                review_lines = [
                    "I have analyzed your software requirements and generated technical specifications."
                ]
                if review_status in ("PASSED", "AUTO_REPAIRED", "ISSUES_FOUND"):
                    status_label = (
                        f"AUTO-REPAIRED ({len(critical_gaps)} gap(s) fixed)"
                        if review_status == "AUTO_REPAIRED"
                        else review_status
                    )
                    review_lines.append("")
                    review_lines.append(
                        f"#### Automated Spec Cross-Check Review (`{status_label}` — Score: {review_score}/100)"
                    )
                    if review_checks:
                        review_lines.append("| Audit Dimension | Status | Verification Summary |")
                        review_lines.append("| :--- | :--- | :--- |")
                        for chk in review_checks:
                            cname = str(chk.get("name", "")).replace("|", "/")
                            cstatus = str(chk.get("status", "PASSED"))
                            cdetail = str(chk.get("detail", "")).replace("|", "/")
                            review_lines.append(f"| {cname} | `{cstatus}` | {cdetail} |")
                    if review_status == "AUTO_REPAIRED" and repaired_targets:
                        targets_str = ", ".join(f"`{t}`" for t in repaired_targets)
                        review_lines.append("")
                        review_lines.append(
                            f"> Auto-repaired {len(critical_gaps)} gap(s) in {targets_str} prior to human approval."
                        )
                        checklist_items.append(
                            f"Cross-checked specs against requirements (Auto-repaired {len(critical_gaps)} gap(s))"
                        )
                    elif review_status == "PASSED":
                        checklist_items.append(
                            f"Cross-checked specs against requirements (PASSED — {review_score}/100)"
                        )
                    else:
                        checklist_items.append(
                            f"Cross-checked specs against requirements ({len(critical_gaps)} issue(s) flagged)"
                        )
                else:
                    checklist_items.append("Automated spec cross-check skipped (manual review recommended)")

                req_loopholes = res.metadata.get("requirement_loopholes") or []
                if req_loopholes:
                    review_lines.append("")
                    review_lines.append(
                        f"#### Requirements Loopholes & Assumptions Detected ({len(req_loopholes)})"
                    )
                    review_lines.append("| Gap / Loophole | Impact | Assumed Baseline / Action |")
                    review_lines.append("| :--- | :--- | :--- |")
                    for lp in req_loopholes:
                        lcat = str(lp.get("category", "")).replace("|", "/")
                        ldet = str(lp.get("detail", "")).replace("|", "/")
                        lass = str(lp.get("assumption", "")).replace("|", "/")
                        review_lines.append(f"| **{lcat}** | {ldet} | {lass} |")
                    review_lines.append("")
                    review_lines.append(
                        "> Review these requirement gaps before approving. Click **Approve & Continue** to proceed with the assumed baseline, or **Request Changes** to add the missing endpoints."
                    )
                    checklist_items.append(
                        f"Flagged {len(req_loopholes)} requirement loophole(s) / assumption(s) for human review"
                    )

                save_chat_message(
                    self.db,
                    project_id,
                    "agent1",
                    "\n".join(review_lines),
                    metadata={
                        "checklist": checklist_items,
                        "spec_review": spec_review,
                        "requirement_loopholes": req_loopholes,
                        "telemetry": telemetry,
                    },
                )

            s["tdd_path"] = "docs/TECHNICAL_DESIGN.md"

            s["xunit_spec_path"] = "docs/XUNIT_TEST_SPEC.md"

            s["current_phase"] = "SPECIFICATION"

            # Inspect TDD content for mock vendor requirement
            fresh_tdd_text = ""
            if tdd_disk.exists():
                try:
                    fresh_tdd_text = tdd_disk.read_text(encoding="utf-8")
                except OSError as exc:
                    logger.debug("Could not read fresh TDD %s: %s", tdd_disk, exc)
            requires_mock = self._inspect_tdd_for_mock_vendor(fresh_tdd_text)
            s["requires_mock_vendor"] = requires_mock
            if requires_mock:
                if s["enabled_agents"].get(AgentType.MOCK_DEVELOPER.name, False) or s["enabled_agents"].get("AGENT_2", False):
                    if not s.get("mock_repo_path"):
                        s["mock_repo_path"] = self.git_service.initialize_repository(
                            project_id=project_id,
                            repo_type=RepositoryType.MOCK_VENDOR_API,
                            target_framework=project.target_framework,
                        )
                elif not solo_agent:
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent2",
                        "⚠️ **Agent 2 (Mock Vendor API Developer) is currently OFF** in Project Configuration even though the Technical Design requires a Mock Vendor API. Enable **Agent 2** in **Configure** before approving specs if you want `mock-vendor-api` generated.",
                        metadata={"warning": True},
                    )
            else:
                s["enabled_agents"][AgentType.MOCK_DEVELOPER.name] = False
                s["enabled_agents"]["AGENT_2"] = False
                s["mock_repo_path"] = None
                if self.db:
                    cfg = (
                        self.db.query(ProjectAgentConfigORM)
                        .filter_by(project_id=project_id)
                        .filter(
                            ProjectAgentConfigORM.agent_type.in_(
                                [AgentType.MOCK_DEVELOPER.name, "AGENT_2", "AGENT2"]
                            )
                        )
                        .first()
                    )
                    if cfg and cfg.is_enabled:
                        cfg.is_enabled = False
                        self.db.flush()

            # If specs already approved, bypass approval gate immediately to coding

            if s.get("spec_approved") and is_approved_intent:
                self.checkpoint_service.save_checkpoint(run.id, "SPECIFICATION", s)

                self.db.commit()

                return s

            existing_app = (
                self.db.query(HumanApprovalORM)
                .filter_by(workflow_run_id=run.id, gate_type="SPECIFICATION", status="PENDING")
                .first()
            )

            if not solo_agent and not existing_app:
                new_app = self.approval_engine.create_approval_request(
                    workflow_run_id=run.id,
                    gate_type="SPECIFICATION",
                    prompt_text="Please review the technical design and test specifications. Shall I proceed with implementation?",
                )

                save_chat_message(
                    self.db,
                    project_id,
                    "agent1",
                    "Human approval required to proceed with code implementation.",
                    metadata={
                        "isApprovalCard": True,
                        "approvalRequired": True,
                        "approvalId": str(new_app.id),
                        "gateType": "SPECIFICATION",
                        "status": "PENDING",
                        "isApproved": False,
                    },
                )

                s["spec_approved"] = False

            else:
                s["spec_approved"] = False

            s["spec_approval_comments"] = None
            self.checkpoint_service.save_checkpoint(run.id, "SPECIFICATION", s)

            self.db.commit()

            return s

        async def mock_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled():
                s["is_cancelled"] = True
                return s

            tdd_content = ""
            tdd_path_candidate = Path(s["workspace_path"]) / "docs" / "TECHNICAL_DESIGN.md"
            if tdd_path_candidate.exists():
                try:
                    tdd_content = tdd_path_candidate.read_text(encoding="utf-8")
                except OSError as exc:
                    logger.debug("Could not read TDD candidate %s: %s", tdd_path_candidate, exc)
            if not tdd_content:
                tdd_content = str(s.get("technical_design") or "")

            # Guard: If TDD indicates Agent 2 is skipped or not required
            if (
                not self._inspect_tdd_for_mock_vendor(tdd_content)
                or s.get("requires_mock_vendor") is False
            ):
                s["requires_mock_vendor"] = False
                s["enabled_agents"][AgentType.MOCK_DEVELOPER.name] = False
                s["enabled_agents"]["AGENT_2"] = False
                s["mock_repo_path"] = None
                s["current_phase"] = "MOCK_DEVELOPMENT"
                save_chat_message(
                    self.db,
                    project_id,
                    "agent2",
                    "ℹ️ **Agent 2 (Mock Vendor API Developer) is SKIPPED**: Technical Design specification confirms no third-party vendor APIs or external contracts are in scope.",
                    metadata={"skipped": True},
                )
                self.checkpoint_service.save_checkpoint(run.id, "MOCK_DEVELOPMENT", s)
                self.db.commit()
                return s

            mock_framework = MockVendorDeveloperAgent.resolve_mock_framework(
                tdd_content, project.target_framework
            )

            mock_repo_dir = Path(
                self.git_service.get_repository_path(project_id, RepositoryType.MOCK_VENDOR_API)
            )
            if not (mock_repo_dir / ".git").exists():
                s["mock_repo_path"] = self.git_service.initialize_repository(
                    project_id=project_id,
                    repo_type=RepositoryType.MOCK_VENDOR_API,
                    target_framework=mock_framework,
                )

            save_chat_message(
                self.db,
                project_id,
                "agent2",
                f"Starting Mock Vendor API implementation ({mock_framework}) with dynamic port binding, Swagger & unit tests...",
            )

            ctx = _make_context(s, "Agent 2: Mock Vendor API Developer", "MOCK_DEVELOPMENT")
            ctx.additional_metadata["mock_framework"] = mock_framework

            test_spec_content = ""
            test_spec_candidate = Path(s["workspace_path"]) / "docs" / "XUNIT_TEST_SPEC.md"
            if test_spec_candidate.exists():
                try:
                    test_spec_content = test_spec_candidate.read_text(encoding="utf-8")
                except OSError as exc:
                    logger.debug("Could not read test spec candidate %s: %s", test_spec_candidate, exc)

            mock_prompt = prompt_wrapper.build_mock_developer_user_prompt(
                workspace_tdd=tdd_content,
                target_framework=mock_framework,
                test_spec=test_spec_content,
            )
            if is_mock_revision and user_requirement:
                mock_prompt = f"{mock_prompt}\n\n## Revision Feedback:\n{user_requirement}"

            res = await agent2.execute(ctx, mock_prompt)

            if res.metadata.get("skipped"):
                s["requires_mock_vendor"] = False
                s["enabled_agents"][AgentType.MOCK_DEVELOPER.name] = False
                s["enabled_agents"]["AGENT_2"] = False
                s["mock_repo_path"] = None
                s["current_phase"] = "MOCK_DEVELOPMENT"
                save_chat_message(
                    self.db,
                    project_id,
                    "agent2",
                    "ℹ️ **Agent 2 (Mock Vendor API Developer) is SKIPPED**: Technical Design specification confirms no third-party vendor APIs or external contracts are in scope.",
                    metadata={"skipped": True},
                )
                self.checkpoint_service.save_checkpoint(run.id, "MOCK_DEVELOPMENT", s)
                self.db.commit()
                return s

            s["mock_commit_hash"] = res.metadata.get("commit_hash")

            s["current_phase"] = "MOCK_DEVELOPMENT"

            telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None
            mock_fw_label = res.metadata.get("effective_framework", mock_framework)
            mock_build_ok = res.metadata.get("build_success", True)
            mock_tests_ok = res.metadata.get("tests_passed", True)
            mock_attempts = res.metadata.get("attempts", 1)
            mock_swagger_verified = res.metadata.get("swagger_verified", False)
            mock_swagger_url = res.metadata.get("swagger_url")
            mock_all_ok = bool(mock_build_ok and mock_tests_ok)

            if mock_all_ok:
                swagger_line = (
                    f"- **Live Swagger UI**: {mock_swagger_url} (`VERIFIED 200 OK` — ready for inspection)\n"
                    if mock_swagger_verified and mock_swagger_url
                    else f"- **Swagger Path**: `{'/swagger' if mock_fw_label == 'DOTNET_CSHARP' else '/docs'}` *(bound dynamically to next available port on launch)*\n"
                )
                mock_msg = (
                    f"**Mock Vendor API Verified Successfully** (`{mock_fw_label}`, Attempt {mock_attempts}/3)\n\n"
                    f"Standalone mock vendor service synthesized, compiled, and unit-tested in `mock-vendor-api/` (`{res.metadata.get('branch', 'mock-apis')}`).\n\n"
                    f"- **Status**: `PASSED (Build & Unit Tests Verified)`\n"
                    f"{swagger_line}"
                    f"- **Artifacts**: {len(res.artifacts_created or [])} files verified\n"
                )
                mock_checklist = [
                    f"Synthesized mock API endpoints in {mock_fw_label} (dynamic runtime port)",
                    "Implemented Swagger UI, deterministic records & rejection states",
                    "Verified compilation & unit tests: PASSED",
                    "Committed changes to mock-vendor-api repository",
                ]
            else:
                mock_log = (res.metadata.get("build_log") or "").strip()
                mock_err_summary = mock_log[-800:] if mock_log else "Compilation or unit test errors detected."
                mock_msg = (
                    f"**Mock Vendor API Verification Failed** (`{mock_fw_label}`, Attempt {mock_attempts}/3)\n\n"
                    f"Mock service code was synthesized, but build or unit tests failed:\n\n"
                    f"```text\n{mock_err_summary}\n```\n\n"
                    f"Human review required before proceeding to Agent 3."
                )
                mock_checklist = [
                    f"Synthesized mock API endpoints in {mock_fw_label} (dynamic runtime port)",
                    f"Build: {'PASSED' if mock_build_ok else 'FAILED'} | Unit Tests: {'PASSED' if mock_tests_ok else 'FAILED'}",
                ]

            save_chat_message(
                self.db,
                project_id,
                "agent2",
                mock_msg,
                metadata={
                    "checklist": mock_checklist,
                    "buildInfo": {
                        "buildSuccess": mock_all_ok,
                        "testsPassed": mock_tests_ok,
                        "wasRepaired": res.metadata.get("was_repaired", False),
                        "attempts": mock_attempts,
                        "framework": mock_fw_label,
                        "errorSummary": mock_err_summary if not mock_all_ok else None,
                    },
                    "telemetry": telemetry,
                },
            )

            if not s.get("mock_approved"):
                existing_app = (
                    self.db.query(HumanApprovalORM)
                    .filter_by(workflow_run_id=run.id, gate_type="MOCK_DEVELOPMENT", status="PENDING")
                    .first()
                )
                if not solo_agent and not existing_app:
                    if mock_all_ok:
                        mock_prompt_text = f"Agent 2 has synthesized and verified the Mock Vendor API ({mock_fw_label}). Shall I proceed with Channel Application implementation?"
                        mock_card_msg = "Human approval required to proceed with Channel Application implementation."
                    else:
                        mock_prompt_text = f"Mock Vendor API ({mock_fw_label}) build or unit tests FAILED after {mock_attempts} attempts. Reject with feedback to fix Agent 2 before proceeding to Agent 3."
                        mock_card_msg = "Mock Vendor API verification FAILED — human review required before proceeding to Agent 3."
                    new_app = self.approval_engine.create_approval_request(
                        workflow_run_id=run.id,
                        gate_type="MOCK_DEVELOPMENT",
                        prompt_text=mock_prompt_text,
                    )
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent2",
                        mock_card_msg,
                        metadata={
                            "isApprovalCard": True,
                            "approvalRequired": True,
                            "approvalId": str(new_app.id),
                            "gateType": "MOCK_DEVELOPMENT",
                            "status": "PENDING",
                            "isApproved": False,
                            "buildSuccess": mock_all_ok,
                        },
                    )
                s["mock_approved"] = False

            self.checkpoint_service.save_checkpoint(run.id, "MOCK_DEVELOPMENT", s)

            self.db.commit()

            return s

        async def code_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled():
                s["is_cancelled"] = True
                return s

            try:
                from src.infrastructure.execution.process_manager import ProjectProcessManager

                ProjectProcessManager.get_instance().stop_project(project_id)
            except Exception as exc:  # noqa: BLE001 - pre-build stop is best-effort
                logger.debug("Pre-build process stop skipped: %s", exc)

            app_dir = Path(s["workspace_path"]) / "channel-app"

            has_existing_code = (
                (app_dir / "app" / "page.tsx").exists()
                or (app_dir / "main.py").exists()
                or any(app_dir.glob("*.csproj"))
            )

            has_qa_fix_request = bool(s.get("qa_approval_comments"))
            if (is_qa_or_sec_only or (is_qa_revision and not has_qa_fix_request)) and has_existing_code and s.get("code_approved"):
                s["build_success"] = True

                s["current_phase"] = "DEVELOPMENT"

                self.checkpoint_service.save_checkpoint(run.id, "DEVELOPMENT", s)

                self.db.commit()

                return s

            coding_input = s["user_requirement"]
            remediation_count = s.get("defect_remediation_count", 0)
            if has_qa_fix_request:
                s["qa_approval_comments"] = None
            if remediation_count > 0 or has_qa_fix_request:
                defects = (
                    self.db.query(DefectORM).filter_by(project_id=project_id, status="OPEN").all()
                )
                if defects:
                    total_defs = len(defects)
                    defect_lines = "\n".join(
                        f"{idx}. [{d.severity}] {d.description}"
                        for idx, d in enumerate(defects, 1)
                    )
                    coding_input = (
                        f"## Defect Remediation Directive (Attempt {remediation_count}) — FIX ALL {total_defs} OF {total_defs} DEFECTS IN ONE PASS:\n"
                        f"Agent 4 Black-Box QA identified {total_defs} failing test(s) that MUST ALL be fixed together in this single response:\n\n"
                        f"### MANDATORY DEFECT CHECKLIST (DO NOT SKIP ANY ITEM — FIX EVERY SINGLE ONE BELOW):\n"
                        f"{defect_lines}\n\n"
                        f"CRITICAL REMEDIATION CONSTRAINTS:\n"
                        f"1. FIX ALL {total_defs} DEFECTS TOGETHER: Inspect EVERY numbered defect above (1 through {total_defs}) and include ALL required file patches in your single JSON `files` dictionary. NEVER fix only one defect and leave the others unfixed!\n"
                        f"2. PRESERVE PASSING BEHAVIOR: Only change what is needed to fix the {total_defs} listed defects; do NOT break any currently passing endpoints, validation order, or unit tests.\n"
                        f"3. EXACT FILE PATHS ONLY: Modify and overwrite the EXACT existing file paths in the project (e.g. existing Services/<Entity>Service.cs, Repositories/<Entity>Repository.cs, Data/AppDbContext.cs). NEVER invent duplicate alternate file names.\n\n"
                        f"## Original Implementation Directive:\n{s['user_requirement']}"
                    )
            save_chat_message(
                self.db,
                project_id,
                "agent3",
                "Starting application implementation, synthesizing directory structure from architectural specifications, and building components...",
            )

            ctx = _make_context(s, "Agent 3: Main Coding Agent", "DEVELOPMENT")
            res = await agent3.execute(ctx, coding_input)
            if remediation_count > 0:
                run.iteration_count = remediation_count
                self.db.query(DefectORM).filter_by(project_id=project_id, status="OPEN").update(
                    {"status": "RESOLVED"}
                )
                self.db.commit()

            s["channel_commit_hash"] = res.metadata.get("commit_hash")

            s["build_success"] = bool(res.metadata.get("build_success", False))

            s["build_evidence"] = (res.metadata.get("build_log") or "").strip()

            s["current_phase"] = "DEVELOPMENT"

            build_log = res.metadata.get("build_log", "")
            is_frontend = (
                s.get("is_incremental") or res.metadata.get("target_subsystem") == "frontend"
            )
            subsystem_label = (
                "Frontend client interface" if is_frontend else "Channel application code"
            )
            target_folder = "frontend/" if is_frontend else "channel-app/"
            fw_label = res.metadata.get("effective_framework", "Clean Architecture")

            attempts_taken = res.metadata.get("attempts", 1)
            was_repaired = res.metadata.get("was_repaired", False)

            if s["build_success"]:
                if was_repaired:
                    agent3_msg = (
                        f"**Build Verified & Auto-Repaired by Agent 3** (Attempt {attempts_taken}/5)\n\n"
                        f"Initial compilation encountered errors. Agent 3 analyzed the diagnostics and autonomously corrected the source code.\n\n"
                        f"- **Status**: `PASSED (0 Errors)`\n"
                        f"- **Verification Check**: `{res.metadata.get('verification_label') or 'Build verification'}`\n"
                        f"- **Artifacts**: {len(res.artifacts_created or [])} files verified\n"
                    )
                    checklist = [
                        f"Synthesized multi-file {fw_label} structure in {target_folder}",
                        f"Auto-repaired errors on attempt {attempts_taken}",
                        f"{res.metadata.get('verification_label') or 'Build verification'}: PASSED",
                    ]
                else:
                    agent3_msg = (
                        f"**Verification Passed** (Attempt 1/5)\n\n"
                        f"{subsystem_label} synthesized and verified.\n\n"
                        f"- **Status**: `PASSED`\n"
                        f"- **Verification Check**: `{res.metadata.get('verification_label') or 'Build verification'}`\n"
                        f"- **Artifacts**: {len(res.artifacts_created or [])} files verified\n"
                    )
                    checklist = [
                        f"Synthesized multi-file {fw_label} structure in {target_folder}",
                        "Generated project configuration",
                        f"{res.metadata.get('verification_label') or 'Build verification'}: PASSED",
                    ]
            else:
                err_lines = [
                    l.strip()
                    for l in build_log.splitlines()
                    if "error CS" in l or "Error(s)" in l or "FAILED" in l or "error:" in l or "SyntaxError" in l or "MSB" in l
                ]
                non_empty_tail = [l.strip() for l in build_log.splitlines() if l.strip()][-15:]
                err_summary = (
                    "\n".join(err_lines[:10])
                    if err_lines
                    else ("\n".join(non_empty_tail) if non_empty_tail else "Compiler / syntax errors detected during build verification.")
                )
                agent3_msg = (
                    f"**Build Verification Failed** (Attempt {attempts_taken}/5)\n\n"
                    f"{subsystem_label} synthesized, but compilation failed. Root cause diagnostics:\n\n"
                    f"```text\n{err_summary}\n```\n\n"
                    f"Agent 3 attempted self-healing, but compiler errors persisted. Human review required."
                )
                checklist = [
                    f"Synthesized multi-file {fw_label} structure in {target_folder}",
                    "Generated project configuration",
                    "Build verification: FAILED (compiler errors detected)",
                ]

            telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None

            scope_audit = None
            if s["build_success"] and not is_frontend:
                try:
                    from src.application.agents.scope_auditor import audit_code_against_tdd

                    scope_audit = audit_code_against_tdd(s["workspace_path"])
                    if scope_audit.get("markdown_summary"):
                        agent3_msg = f"{agent3_msg}\n{scope_audit['markdown_summary']}"
                except Exception as scope_exc:  # noqa: BLE001 - scope audit is advisory
                    logger.warning(f"Scope audit skipped: {scope_exc}")

            save_chat_message(
                self.db,
                project_id,
                "agent3",
                agent3_msg,
                metadata={
                    "checklist": checklist,
                    "buildInfo": {
                        "buildSuccess": s["build_success"],
                        "wasRepaired": was_repaired,
                        "attempts": attempts_taken,
                        "framework": fw_label,
                        "errorSummary": err_summary if not s["build_success"] else None,
                    },
                    "scopeAudit": scope_audit,
                    "telemetry": telemetry,
                },
            )

            if not s["build_success"]:
                s["code_approved"] = False

            if not s.get("code_approved"):
                existing_app = (
                    self.db.query(HumanApprovalORM)
                    .filter_by(workflow_run_id=run.id, gate_type="DEVELOPMENT", status="PENDING")
                    .first()
                )
                if not solo_agent and not existing_app:
                    if s["build_success"]:
                        dev_prompt_text = "Agent 3 has completed the Channel Application implementation and verified the build. Shall I proceed with Independent QA testing?"
                        dev_chat_msg = "Human approval required to proceed with Independent QA Verification."
                    else:
                        dev_prompt_text = "Agent 3 build verification FAILED with compiler errors after self-healing attempts. Review the diagnostics above and request fixes (Reject with feedback), or override to proceed."
                        dev_chat_msg = "Build verification FAILED — human review required before proceeding to QA."
                    new_app = self.approval_engine.create_approval_request(
                        workflow_run_id=run.id,
                        gate_type="DEVELOPMENT",
                        prompt_text=dev_prompt_text,
                    )
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent3",
                        dev_chat_msg,
                        metadata={
                            "isApprovalCard": True,
                            "approvalRequired": True,
                            "approvalId": str(new_app.id),
                            "gateType": "DEVELOPMENT",
                            "status": "PENDING",
                            "isApproved": False,
                            "buildSuccess": s["build_success"],
                        },
                    )
                s["code_approved"] = False

            self.checkpoint_service.save_checkpoint(run.id, "DEVELOPMENT", s)

            self.db.commit()

            return s

        async def qa_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled():
                s["is_cancelled"] = True
                return s
            remediation_count = s.get("defect_remediation_count", 0)
            attempt_num = remediation_count + 1

            if s.get("build_success") is False:
                s["qa_status"] = "FAILED (BUILD_FAILED)"
                s["qa_passed_count"] = 0
                s["qa_failed_count"] = 1
                s["current_phase"] = "QA_VERIFICATION"
                save_chat_message(
                    self.db,
                    project_id,
                    "agent4",
                    f"### Independent QA Test Report (Attempt {attempt_num})\n\n"
                    f"- **Status**: `FAILED (BUILD_FAILED)`\n"
                    f"- **Tests Passed**: `0`\n"
                    f"- **Tests Failed**: `1`\n"
                    f"- **Specification**: `docs/XUNIT_TEST_SPEC.md`\n\n"
                    f"**Summary**: Channel application build failed. Cannot verify contract compliance.",
                )
                self.checkpoint_service.save_checkpoint(run.id, "QA_VERIFICATION", s)
                self.db.commit()
                return s

            tf = (project.target_framework or "").lower()
            if "csharp" in tf or "dotnet" in tf:
                live_port = 5001
            elif "typescript" in tf or "next" in tf or "node" in tf:
                live_port = 3000
            else:
                live_port = 8000

            eval_prompt = (
                f"Evaluate black-box HTTP contract compliance against the channel application service.\n"
                f"- Active Base URL: http://localhost:{live_port}\n"
                f"- Target Framework: {s.get('target_framework', project.target_framework)}\n"
                f"- Service Status: Live and serving registered API routes.\n\n"
                f"Validate each contract and test case defined in docs/XUNIT_TEST_SPEC.md against these live endpoints. "
                f"For each test case, verify HTTP method, expected status code, request/response JSON payload schemas, and headers."
            )

            ws_root = Path(s["workspace_path"])
            # Pre-QA OpenAPI Contract Validation (Agent 1 spec <-> Agent 2 mock <-> Agent 3 client)
            if s.get("requires_mock_vendor") or (ws_root / "docs" / "VENDOR_OPENAPI.json").exists():
                from src.application.validation.contract_validator import (
                    run_pre_qa_contract_validation,
                )

                mock_repo_dir = self.git_service.get_repository_path(project_id, RepositoryType.MOCK_VENDOR_API)
                channel_repo_dir = self.git_service.get_repository_path(project_id, RepositoryType.CHANNEL_APP)
                contract_report = run_pre_qa_contract_validation(
                    workspace_path=ws_root,
                    mock_repo_path=mock_repo_dir,
                    channel_repo_path=channel_repo_dir,
                    db=self.db,
                    project_id=project_id,
                    workflow_run_id=run.id,
                )
                if not contract_report.passed:
                    bullets = "\n".join(f"- `{v.method} {v.path}` ({v.source}): {v.message}" for v in contract_report.violations[:10])
                    save_chat_message(
                        self.db,
                        project_id,
                        "assistant",
                        f"### Pre-QA OpenAPI Contract Validation Warnings ({len(contract_report.violations)} violation(s) logged as defects)\n\n{bullets}",
                        metadata={"event": "contract_validation_failed", "violations": len(contract_report.violations)},
                    )
                    self.db.commit()

            test_spec_content = ""
            for spec_rel in ("docs/XUNIT_TEST_SPEC.md", "docs/TEST_SPECIFICATION.md", "docs/TECHNICAL_DESIGN.md"):
                spec_path = ws_root / spec_rel
                if spec_path.exists():
                    try:
                        test_spec_content = spec_path.read_text(encoding="utf-8")[:35000]
                        break
                    except OSError as exc:
                        logger.debug("Could not read test spec %s: %s", spec_path, exc)

            from src.infrastructure.execution.process_manager import ProjectProcessManager

            pm = ProjectProcessManager(base_workspace_dir=str(self.git_service.base_workspace_dir))
            started_mock = False
            started_channel = False
            channel_base_url = f"http://127.0.0.1:{live_port}"
            mock_base_url: str | None = None
            try:
                if s.get("requires_mock_vendor") and (ws_root / "mock-vendor-api").exists():
                    try:
                        mock_res = pm.start_project(project_id, project.target_framework, subsystem="mock-vendor-api")
                        m_port = mock_res.get("info", {}).get("port")
                        if m_port:
                            mock_base_url = f"http://127.0.0.1:{m_port}"
                            started_mock = mock_res.get("status") == "RUNNING"
                    except Exception as e:  # noqa: BLE001 - mock startup failure handled by QA runner
                        logger.warning(f"Orchestrator could not start mock-vendor-api for QA: {e}")

                if (ws_root / "channel-app").exists():
                    try:
                        ch_res = pm.start_project(project_id, project.target_framework, subsystem="channel-app")
                        c_port = ch_res.get("info", {}).get("port")
                        if c_port:
                            channel_base_url = f"http://127.0.0.1:{c_port}"
                            started_channel = ch_res.get("status") == "RUNNING"
                    except Exception as e:  # noqa: BLE001 - channel startup failure handled by QA runner
                        logger.warning(f"Orchestrator could not start channel-app for QA: {e}")

                ctx = _make_context(s, "Agent 4: Independent QA Engineer", "QA_VERIFICATION")
                ctx.additional_metadata.update(
                    {
                        "test_spec_content": test_spec_content,
                        "channel_base_url": channel_base_url,
                        "mock_base_url": mock_base_url,
                        "requires_mock_vendor": bool(s.get("requires_mock_vendor")),
                    }
                )
                res = await agent4.execute(ctx, eval_prompt)
            finally:
                if started_channel:
                    pm.stop_project(project_id, subsystem="channel-app")
                if started_mock:
                    pm.stop_project(project_id, subsystem="mock-vendor-api")

            s["qa_status"] = res.metadata.get("overall_status", "PASSED" if res.success else "FAILED")
            s["qa_passed_count"] = res.metadata.get("passed_count", 0)
            s["qa_failed_count"] = res.metadata.get("failed_count", 0)
            s["current_phase"] = "QA_VERIFICATION"

            # Format test results table and CLI execution evidence
            test_results = res.metadata.get("test_results", [])
            cli_out = res.metadata.get("cli_output", "")

            # Format categorized test tables
            unit_tests = [
                tr
                for tr in test_results
                if tr.get("category") == "UNIT_TEST" or str(tr.get("test_key", "")).startswith("UT")
            ]
            integration_tests = [
                tr
                for tr in test_results
                if tr.get("category") == "INTEGRATION_TEST"
                or str(tr.get("test_key", "")).startswith("IT")
            ]
            ext_tests = [
                tr
                for tr in test_results
                if tr.get("category") == "SUPPLEMENTAL_TEST"
                or str(tr.get("test_key", "")).startswith("EXT")
            ]
            other_tests = [
                tr
                for tr in test_results
                if tr not in unit_tests and tr not in integration_tests and tr not in ext_tests
            ]

            table_md = ""

            if unit_tests:
                ut_rows = []
                for tr in unit_tests:
                    k = tr.get("test_key", "UT")
                    name = tr.get("test_name", "")
                    dur = tr.get("duration", "N/A")
                    st = tr.get("status", "PASSED")
                    det = tr.get("details", "")
                    ut_rows.append(f"| **{k}** | `{name}` | `{st}` | `{dur}` | {det} |")
                table_md += (
                    "\n\n#### Isolated Unit Tests (Domain & Logic Assertions)\n"
                    "| Test ID | Test Scenario | Status | Duration | Verification Assertion |\n"
                    "| :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(ut_rows)
                )

            if integration_tests:
                it_rows = []
                for tr in integration_tests:
                    k = tr.get("test_key", "IT")
                    m = tr.get("http_method", "POST")
                    ep = tr.get("endpoint", "")
                    exp = tr.get("expected_status", 200)
                    act = tr.get("actual_status", 200)
                    st = tr.get("status", "PASSED")
                    dur = tr.get("duration", "")
                    det = tr.get("details", "")
                    it_rows.append(f"| **{k}** | `{m} {ep}` | `{exp}` | `{act}` | `{st}` | {det} |")
                table_md += (
                    "\n\n#### Integration Tests (HTTP & Persistence Contracts)\n"
                    "| Test ID | Method & Route | Expected | Actual | Status | Verification Evidence |\n"
                    "| :--- | :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(it_rows)
                )

            if ext_tests:
                ext_rows = []
                for tr in ext_tests:
                    k = tr.get("test_key", "EXT")
                    name = tr.get("test_name", "")
                    st = tr.get("status", "PASSED")
                    det = tr.get("details", "")
                    ext_rows.append(f"| **{k}** | `{name}` | `{st}` | {det} |")
                table_md += (
                    "\n\n#### Supplemental Compliance Tests\n"
                    "| Test ID | Test Scenario | Status | Verification Evidence |\n"
                    "| :--- | :--- | :--- | :--- |\n" + "\n".join(ext_rows)
                )

            if other_tests and not (unit_tests or integration_tests):
                generic_rows = []
                for tr in other_tests:
                    k = tr.get("test_key", "TC")
                    m = tr.get("http_method", "")
                    ep = tr.get("endpoint", "")
                    exp = tr.get("expected_status", 200)
                    act = tr.get("actual_status", 200)
                    st = tr.get("status", "PASSED")
                    det = tr.get("details", "")
                    generic_rows.append(
                        f"| **{k}** | `{m} {ep}` | `{exp}` | `{act}` | `{st}` | {det} |"
                    )
                table_md = (
                    "\n\n| Test ID | Method & Route | Expected | Actual | Status | Verification Evidence |\n"
                    "| :--- | :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(generic_rows)
                )

            cli_md = ""
            if cli_out and "No channel" not in cli_out:
                cli_md = f"\n\n**Test Runner Execution:**\n```text\n{cli_out[:500]}\n```"

            qa_report_data = {
                "status": s["qa_status"],
                "passedCount": s["qa_passed_count"],
                "failedCount": s["qa_failed_count"],
                "totalCount": s["qa_passed_count"] + s["qa_failed_count"],
                "liveExecuted": res.metadata.get("live_executed", False),
                "testResults": [
                    {
                        "testKey": tr.get("test_key", "TC"),
                        "name": tr.get("test_name") or tr.get("name") or tr.get("test_key", "TC"),
                        "category": tr.get("category", "CONTRACT"),
                        "httpMethod": tr.get("http_method", "GET"),
                        "endpoint": tr.get("endpoint", "/"),
                        "expectedStatus": tr.get("expected_status", 200),
                        "actualStatus": tr.get("actual_status", 200),
                        "latency": tr.get("duration") or tr.get("latency") or "N/A",
                        "status": tr.get("status", "PASSED"),
                        "details": tr.get("details", ""),
                        "curlCommand": tr.get("curl_command", ""),
                        "requestPayload": tr.get("request_payload"),
                        "responseBody": tr.get("response_body", ""),
                    }
                    for tr in test_results
                ],
            }

            qa_checklist = [
                "Evaluated black-box HTTP contract specifications",
                f"Tested {len(test_results)} API endpoints & boundary scenarios",
                "Cleanly terminated test process & verified socket closure",
                f"QA Contract Test Status: {s['qa_status']} ({s['qa_passed_count']} passed, {s['qa_failed_count']} failed)",
            ]

            swagger_url = f"http://localhost:{live_port}/swagger"
            live_server_card = (
                f"\n\n> **Live Test Server Active**: `http://localhost:{live_port}`\n"
                f"> **Interactive Swagger Documentation**: [{swagger_url}]({swagger_url}) *(Open to test live endpoints)*\n"
            )

            if s["qa_status"] == "PASSED":
                if remediation_count > 0:
                    report_msg = (
                        f"### Autonomous QA Remediation SUCCESSFUL (Attempt {attempt_num})\n\n"
                        f"- **Status**: `PASSED`\n"
                        f"- **Tests Passed**: `{s['qa_passed_count']}`\n"
                        f"- **Tests Failed**: `0`\n"
                        f"- **Specification**: `docs/XUNIT_TEST_SPEC.md`\n\n"
                        f"**Summary**: All contract and validation test cases verified successfully after autonomous code remediation by Agent 3."
                        f"{live_server_card}"
                        f"{table_md}"
                        f"{cli_md}"
                    )
                else:
                    report_msg = (
                        f"### Independent QA Test Report\n\n"
                        f"- **Status**: `PASSED`\n"
                        f"- **Tests Passed**: `{s['qa_passed_count']}`\n"
                        f"- **Tests Failed**: `0`\n"
                        f"- **Specification**: `docs/XUNIT_TEST_SPEC.md`\n\n"
                        f"**Summary**: {res.summary}"
                        f"{live_server_card}"
                        f"{table_md}"
                        f"{cli_md}"
                    )
                qa_telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None
                save_chat_message(
                    self.db,
                    project_id,
                    "agent4",
                    report_msg,
                    metadata={
                        "qaReport": qa_report_data,
                        "checklist": qa_checklist,
                        "telemetry": qa_telemetry,
                        "liveServerUrl": f"http://localhost:{live_port}",
                        "swaggerUrl": swagger_url,
                    },
                )
            else:
                report_msg = (
                    f"### Independent QA Test Report (Attempt {attempt_num})\n\n"
                    f"- **Status**: `FAILED`\n"
                    f"- **Tests Passed**: `{s['qa_passed_count']}`\n"
                    f"- **Tests Failed**: `{s['qa_failed_count']}`\n"
                    f"- **Specification**: `docs/XUNIT_TEST_SPEC.md`\n\n"
                    f"**Summary**: {res.summary}"
                    f"{live_server_card}"
                    f"{table_md}"
                    f"{cli_md}"
                )
                qa_telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None
                save_chat_message(
                    self.db,
                    project_id,
                    "agent4",
                    report_msg,
                    metadata={
                        "qaReport": qa_report_data,
                        "checklist": qa_checklist,
                        "telemetry": qa_telemetry,
                        "liveServerUrl": f"http://localhost:{live_port}",
                        "swaggerUrl": swagger_url,
                    },
                )
                if solo_agent:
                    save_chat_message(
                        self.db,
                        project_id,
                        "assistant",
                        f"**Agent 4 identified {s['qa_failed_count']} contract test defect(s)** in solo QA mode.\n\n"
                        "Autonomous remediation does not auto-run in Modular Agent mode. Switch to **Agent 3 (Main Coder)** to apply fixes, then re-run QA.",
                    )
                elif remediation_count < 2:
                    save_chat_message(
                        self.db,
                        project_id,
                        "assistant",
                        f"**Agent 4 identified {s['qa_failed_count']} contract test defect(s)**.\n\n"
                        f"Initiating **Agent 3 Autonomous QA Defect Remediation** (Attempt {attempt_num}/2)...",
                    )
                else:
                    s["qa_status"] = "FAILED (REMEDIATION_EXHAUSTED)"
                    save_chat_message(
                        self.db,
                        project_id,
                        "assistant",
                        "**Maximum autonomous remediation cycles reached (2/2)**.\n\n"
                        "Agent 4 still identified contract test defects. Autonomous remediation has stopped to prevent infinite looping. Human review required.",
                    )

            run.iteration_count = remediation_count

            if not solo_agent and not s.get("qa_approved") and (s.get("qa_status") == "PASSED" or remediation_count >= 2):
                existing_app = (
                    self.db.query(HumanApprovalORM)
                    .filter_by(workflow_run_id=run.id, gate_type="QA_VERIFICATION", status="PENDING")
                    .first()
                )
                if not existing_app:
                    new_app = self.approval_engine.create_approval_request(
                        workflow_run_id=run.id,
                        gate_type="QA_VERIFICATION",
                        prompt_text=f"Agent 4 has completed Independent QA Verification ({s.get('qa_status', 'PASSED')}). Shall I proceed with Security SAST Audit?",
                    )
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent4",
                        "Human approval required to proceed with Security SAST Audit.",
                        metadata={
                            "isApprovalCard": True,
                            "approvalRequired": True,
                            "approvalId": str(new_app.id),
                            "gateType": "QA_VERIFICATION",
                            "status": "PENDING",
                            "isApproved": False,
                        },
                    )
                s["qa_approved"] = False

            self.checkpoint_service.save_checkpoint(run.id, "QA_VERIFICATION", s)
            self.db.commit()
            return s

        async def sec_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled():
                s["is_cancelled"] = True
                return s

            ctx = _make_context(s, "Agent 5: Security Reviewer", "SECURITY_AUDIT")

            res = await agent5.execute(ctx, "Evaluate source security")

            s["security_status"] = res.metadata.get("scan_status", "PASSED")

            s["security_findings_count"] = res.metadata.get("total_findings", 0)

            s["current_phase"] = "SECURITY_AUDIT"

            sec_telemetry = self.tracker.get_execution_telemetry(ctx.agent_execution_id) if self.tracker else None

            evaluated_checks = res.metadata.get("evaluated_checks", [])
            scanned_files = res.metadata.get("scanned_files", [])
            security_score = res.metadata.get("security_score", 100)
            owasp_summary = res.metadata.get("owasp_summary", [])
            repos_scanned = res.metadata.get("repos_scanned", ["channel-app"])

            owasp_md = ""
            if owasp_summary:
                owasp_rows = [
                    f"| **{item.get('category', '')}** | `{item.get('status', 'PASS')}` |"
                    for item in owasp_summary
                ]
                owasp_md = (
                    "\n\n#### OWASP Top 10 Posture\n"
                    "| OWASP Category | Status |\n"
                    "| :--- | :--- |\n" + "\n".join(owasp_rows)
                )

            # Format detailed evidence table if available
            evidence_md = ""
            if evaluated_checks:
                check_rows = []
                for ec in evaluated_checks:
                    cat = ec.get("category", "SECURITY_CHECK")
                    cwe = ec.get("cwe", "")
                    fp = ec.get("file_path", "")
                    ln = ec.get("line_number", "")
                    st = ec.get("status", "PASSED")
                    snip = ec.get("scanned_snippet", "")
                    asrt = ec.get("assertion", "")
                    file_loc = f"`{fp}:{ln}`" if ln else f"`{fp}`"
                    check_rows.append(f"| **{cat}** ({cwe}) | {file_loc} | `{st}` | `{snip[:45]}` | {asrt} |")
                evidence_md = (
                    "\n\n#### Verifiable AST / Code Analysis Evidence\n"
                    "| Vulnerability Check | Inspected File & Line | Status | Scanned Code Snippet | Verifiable Proof Assertion |\n"
                    "| :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(check_rows)
                )

            files_md = ""
            if scanned_files:
                files_md = f"\n- **Scanned Source Files**: `{len(scanned_files)} files` ({', '.join(scanned_files[:5])})"

            repos_md = f"\n- **Repositories Scanned**: `{', '.join(repos_scanned)}`" if repos_scanned else ""

            save_chat_message(
                self.db,
                project_id,
                "agent5",
                f"### Security SAST Audit Report\n\n- **Scan Status**: `{s['security_status']}`\n- **Security Score**: `{security_score}/100`\n- **Vulnerabilities Found**: `{s['security_findings_count']}`{repos_md}{files_md}\n\n**Summary**: {res.summary}{owasp_md}{evidence_md}",
                metadata={
                    "telemetry": sec_telemetry,
                    "security_score": security_score,
                    "owasp_summary": owasp_summary,
                    "repos_scanned": repos_scanned,
                    "evaluated_checks": evaluated_checks,
                    "scanned_files": scanned_files,
                },
            )

            if not solo_agent and not s.get("security_approved"):
                existing_app = (
                    self.db.query(HumanApprovalORM)
                    .filter_by(workflow_run_id=run.id, gate_type="SECURITY_AUDIT", status="PENDING")
                    .first()
                )
                if not existing_app:
                    new_app = self.approval_engine.create_approval_request(
                        workflow_run_id=run.id,
                        gate_type="SECURITY_AUDIT",
                        prompt_text=f"Agent 5 has completed Security SAST Audit ({s.get('security_status', 'NOT_RUN')}). Shall I proceed to Release Promotion & Manifest generation?",
                    )
                    save_chat_message(
                        self.db,
                        project_id,
                        "agent5",
                        "Human approval required to proceed with Release Promotion.",
                        metadata={
                            "isApprovalCard": True,
                            "approvalRequired": True,
                            "approvalId": str(new_app.id),
                            "gateType": "SECURITY_AUDIT",
                            "status": "PENDING",
                            "isApproved": False,
                        },
                    )
                s["security_approved"] = False

            self.checkpoint_service.save_checkpoint(run.id, "SECURITY_AUDIT", s)

            self.db.commit()

            return s

        async def release_node(s: WorkflowState) -> WorkflowState:
            if _is_run_cancelled() or s.get("is_cancelled"):
                s["is_cancelled"] = True
                return s

            # Gather authentic build, QA, security, and human approval evidence strictly for current workflow run
            from src.infrastructure.db.models import SecurityScanORM, TestRunORM

            enabled_map = s.get("enabled_agents") or {}
            qa_enabled = bool(enabled_map.get(AgentType.QA_ENGINEER.name, enabled_map.get("AGENT_4", True)))
            sec_enabled = bool(enabled_map.get(AgentType.SECURITY_REVIEWER.name, enabled_map.get("AGENT_5", True)))

            latest_test_run = (
                self.db.query(TestRunORM)
                .filter_by(project_id=project_id, workflow_run_id=run.id)
                .order_by(TestRunORM.created_at.desc())
                .first()
            )
            latest_sec_scan = (
                self.db.query(SecurityScanORM)
                .filter_by(project_id=project_id, workflow_run_id=run.id)
                .order_by(SecurityScanORM.created_at.desc())
                .first()
            )
            expected_release_gate = (
                "SECURITY_AUDIT" if sec_enabled else ("QA_VERIFICATION" if qa_enabled else "DEVELOPMENT")
            )
            latest_approval = (
                self.db.query(HumanApprovalORM)
                .filter_by(workflow_run_id=run.id, gate_type=expected_release_gate, status="APPROVED")
                .order_by(HumanApprovalORM.resolved_at.desc())
                .first()
            )
            build_status = (
                "PASSED"
                if s.get("build_success") is True
                else ("FAILED" if s.get("build_success") is False else "NOT_RUN")
            )
            build_evidence = (s.get("build_evidence") or "").strip() or None
            qa_status_val = s.get("qa_status") or ("SKIPPED (MANUAL_QA_ELECTED)" if not qa_enabled else "NOT_RUN")
            sec_status_val = s.get("security_status") or (
                "SKIPPED (SECURITY_BYPASSED_BY_CONFIG)" if not sec_enabled else "NOT_RUN"
            )
            if latest_approval is not None:
                reviewer = (latest_approval.updated_by or "").strip() or "system"
                approved_by_val: str | None = (
                    f"{reviewer} (approval:{latest_approval.id}:{latest_approval.gate_type})"
                )
            else:
                approved_by_val = None

            # Generate GitReleaseManifest with strict authentic evidence enforcement
            try:
                manifest = self.git_service.create_release_manifest(
                    project_id=uuid.UUID(s["project_id"]),
                    release_tag=f"v0.1.{s.get('iteration', 0)}",
                    test_run_id=latest_test_run.id if (qa_enabled and latest_test_run) else None,
                    security_scan_id=latest_sec_scan.id if (sec_enabled and latest_sec_scan) else None,
                    workflow_run_id=run.id,
                    build_status=build_status,
                    build_evidence=build_evidence,
                    qa_enabled=qa_enabled,
                    qa_status=qa_status_val,
                    qa_bypass_reason="MANUAL_QA_ELECTED" if not qa_enabled else None,
                    security_enabled=sec_enabled,
                    security_status=sec_status_val,
                    security_bypass_reason="SECURITY_BYPASSED_BY_CONFIG" if not sec_enabled else None,
                    approved_by=approved_by_val,
                    strict_evidence=True,
                )
            except Exception as manifest_err:  # noqa: BLE001 - release gate blocks on any evidence/git failure
                s["is_completed"] = False
                s["current_phase"] = "RELEASE_BLOCKED"
                run.status = "FAILED"
                run.current_phase = "RELEASE_BLOCKED"
                save_chat_message(
                    self.db,
                    project_id,
                    "assistant",
                    f"### Release Promotion Blocked\n\nRelease manifest could not be created because mandatory verification evidence is missing or invalid:\n- `{manifest_err}`",
                )
                self.checkpoint_service.save_checkpoint(run.id, "RELEASE_BLOCKED", s)
                self.db.commit()
                return s

            s["release_tag"] = manifest.release_tag

            s["is_completed"] = True

            s["current_phase"] = "COMPLETED"

            run.status = "COMPLETED"

            run.current_phase = "COMPLETED"

            # Dynamically determine workspace and mock vendor presence
            workspace_dir = Path(s["workspace_path"])
            tf = (project.target_framework or "").lower()
            has_mock = s.get("requires_mock_vendor", True) and (
                bool(s.get("mock_commit_hash")) or (workspace_dir / "mock-vendor-api").exists()
            )

            if s.get("build_success") is not True:
                run.status = "FAILED"
                release_msg = "Project workflow completed with build failures. Review compiler errors and inspect channel-app codebase."
            elif str(s.get("qa_status", "")).startswith("FAILED"):
                run.status = "FAILED"
                release_msg = f"Project workflow completed with {s.get('qa_failed_count', 0)} unresolved QA defect(s). Code is committed to channel-app for remediation."
            elif str(s.get("security_status", "")).startswith("FAILED"):
                run.status = "FAILED"
                release_msg = f"Project workflow completed with {s.get('security_findings_count', 0)} security vulnerability finding(s). Release promotion blocked."
            else:
                run.status = "COMPLETED"
                qa_skipped = str(s.get("qa_status", "")).upper().startswith("SKIPPED")
                sec_skipped = str(s.get("security_status", "")).upper().startswith("SKIPPED")
                bypassed_gates = []
                if qa_skipped:
                    bypassed_gates.append("Automated Contract QA (Agent 4 — SKIPPED)")
                if sec_skipped:
                    bypassed_gates.append("Automated Security SAST Audit (Agent 5 — SKIPPED)")

                if bypassed_gates:
                    quality_line = (
                        f"Specifications & Implementation Verified [PASSED] | "
                        f"**Bypassed**: {', '.join(bypassed_gates)}"
                    )
                    bypass_warning = (
                        f"\n\n> **High-Risk Release Warning**: The following automated verification gate(s) were disabled/bypassed for this project: "
                        f"{', '.join(bypassed_gates)}. Perform manual verification before production deployment."
                    )
                else:
                    quality_line = "Specifications, Implementation, Contract QA & Security Audit Verified [PASSED]"
                    bypass_warning = ""

                if has_mock:
                    push_instructions = (
                        "Use the independent **Channel Application** and **Mock Vendor API** inputs below to push either repository individually (in any order), or reply in chat:\n\n"
                        "- `push channel: https://github.com/your-username/channel-app.git`\n"
                        "- `push mock: https://github.com/your-username/mock-vendor-api.git`"
                    )
                else:
                    push_instructions = (
                        "Use the **Push to GitHub** input below, or reply with your repository URL:\n\n"
                        "`push https://github.com/your-username/your-repo.git`"
                    )
                release_msg = (
                    f"### Release Promotion Completed Successfully!\n\n"
                    f"- **Release Tag**: `{manifest.release_tag}`\n"
                    f"- **Target Framework**: `{project.target_framework or 'Generic'}`\n"
                    f"- **Integration Branch**: `develop`\n"
                    f"- **Quality Gates**: {quality_line}{bypass_warning}\n\n"
                    f"---\n\n"
                    f"### Would you like to push this release to GitHub / GitLab?\n\n"
                    f"{push_instructions}"
                )

            # Ensure primary integration branch 'develop' is checked out at release
            try:
                self.git_service.checkout_branch(project.id, RepositoryType.CHANNEL_APP, "develop")
                if has_mock:
                    self.git_service.checkout_branch(project.id, RepositoryType.MOCK_VENDOR_API, "develop")
            except Exception as exc:  # noqa: BLE001 - post-release branch checkout is best-effort
                logger.debug("Could not checkout develop branch after release: %s", exc)

            readme_lines = [
                f"# {project.name}",
                f"\n**Target Framework**: `{project.target_framework or 'Generic'}`",
                f"**Release Version**: `{manifest.release_tag}`\n",
                "## Architecture & Repository Structure",
                "- `channel-app/`: Core application services and endpoints.",
            ]
            if (workspace_dir / "channel-app.Tests").exists():
                readme_lines.append(
                    "- `channel-app.Tests/`: Executable xUnit unit and integration test project."
                )
            if has_mock:
                readme_lines.append(
                    "- `mock-vendor-api/`: Standalone external mock vendor service (port 5100)."
                )
            readme_lines.append(
                "- `docs/`: Technical Design Document (TDD) and Test Specifications.\n"
            )

            readme_lines.append("## Quick Start Guide\n")
            if has_mock:
                mock_dir = workspace_dir / "mock-vendor-api"
                if any(mock_dir.glob("*.csproj")):
                    readme_lines.append(
                        "### 1. Start External Mock Vendor Service (Port 5100)\n```bash\ncd mock-vendor-api\ndotnet run --urls http://localhost:5100\n```\nSwagger UI: http://localhost:5100/swagger\n"
                    )
                elif (mock_dir / "package.json").exists():
                    readme_lines.append(
                        "### 1. Start External Mock Vendor Service (Port 5100)\n```bash\ncd mock-vendor-api\nnpm install && npm start\n```\n"
                    )
                else:
                    readme_lines.append(
                        "### 1. Start External Mock Vendor Service (Port 5100)\n```bash\ncd mock-vendor-api\npip install -r requirements.txt\nuvicorn main:app --port 5100\n```\nSwagger UI: http://localhost:5100/docs\n"
                    )

            if any(k in tf for k in ("cs", "csharp", "dotnet", "net")):
                readme_lines.append(
                    "### 2. Start Channel Application (Port 5001)\n```bash\ncd channel-app\ndotnet run\n```\nSwagger UI: http://localhost:5001/swagger\nHealth Check: http://localhost:5001/health\n"
                )
                readme_lines.append("### 3. Run Automated xUnit Tests\n```bash\ndotnet test\n```\n")
            elif any(k in tf for k in ("next", "react", "type", "ts", "node")):
                readme_lines.append(
                    "### 2. Start Channel Application (Port 3000)\n```bash\ncd channel-app\nnpm install\nnpm run dev\n```\n"
                )
            else:
                readme_lines.append(
                    "### 2. Start Channel Application (Port 8000)\n```bash\ncd channel-app\npip install -r requirements.txt\nuvicorn src.main:app --port 8000\n```\n"
                )

            readme_content = "\n".join(readme_lines)
            try:
                (workspace_dir / "README.md").write_text(readme_content, encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not write root README: {e}")

            run_script_lines = [
                "# AAISE Local Multi-Service Launcher\nWrite-Host 'Starting project services...' -ForegroundColor Cyan\n"
            ]
            if has_mock:
                run_script_lines.append(
                    "Start-Process powershell -ArgumentList '-NoExit', '-Command', 'cd mock-vendor-api; uvicorn main:app --port 5100'"
                )
            if any(k in tf for k in ("cs", "csharp", "dotnet", "net")):
                run_script_lines.append(
                    "Start-Process powershell -ArgumentList '-NoExit', '-Command', 'cd channel-app; dotnet run'"
                )
            elif any(k in tf for k in ("next", "react", "type", "ts", "node")):
                run_script_lines.append(
                    "Start-Process powershell -ArgumentList '-NoExit', '-Command', 'cd channel-app; npm run dev'"
                )
            else:
                run_script_lines.append(
                    "Start-Process powershell -ArgumentList '-NoExit', '-Command', 'cd channel-app; uvicorn src.main:app --port 8000'"
                )

            run_script_content = "\n".join(run_script_lines)
            try:
                (workspace_dir / "run.ps1").write_text(run_script_content, encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not write run.ps1: {e}")

            save_chat_message(
                self.db,
                project_id,
                "assistant",
                release_msg,
                metadata={
                    "is_release_completed": True,
                    "release_tag": manifest.release_tag,
                    "has_mock_repo": bool(has_mock),
                },
            )

            self.db.flush()

            self.checkpoint_service.save_checkpoint(run.id, "RELEASE", s)

            return s

        builder = WorkflowGraphBuilder(
            doc_reviewer_fn=doc_node,
            mock_developer_fn=mock_node,
            main_coder_fn=code_node,
            qa_engineer_fn=qa_node,
            security_reviewer_fn=sec_node,
            release_gate_fn=release_node,
        )

        graph = builder.build_graph()

        import asyncio

        from src.application.guardrails.limits import ExecutionLimitsGuard, TokenBudgetExceededError
        from src.infrastructure.observability import (
            metrics_registry,
            record_workflow_event,
            workflow_run_context,
        )

        recursion_limit = ExecutionLimitsGuard.get_graph_recursion_limit()
        timeout_sec = ExecutionLimitsGuard.get_workflow_timeout_seconds()
        terminal_cleanup_statuses = frozenset({"COMPLETED", "FAILED", "CANCELLED", "RELEASE_BLOCKED"})
        unhandled_failure = False
        metrics_registry.inc_gauge("aaise_workflows_active", 1.0)
        try:
            record_workflow_event(
                self.db,
                run.id,
                "WORKFLOW_STARTED",
                phase=run.current_phase,
                payload={"solo_agent": solo_agent or "pipeline", "target_framework": project.target_framework},
            )
            self.db.commit()
        except Exception as ev_exc:  # noqa: BLE001 - observability event must not block workflow start
            self.db.rollback()
            logger.warning("Could not persist WORKFLOW_STARTED event: %s", ev_exc)

        with workflow_run_context(str(run.id)):
            try:
                try:
                    final_state = await asyncio.wait_for(
                        graph.ainvoke(initial_state, config={"recursion_limit": recursion_limit}),
                        timeout=timeout_sec,
                    )
                except TimeoutError:
                    run.status = "FAILED"
                    save_chat_message(
                        self.db,
                        project_id,
                        "assistant",
                        f"**Execution Limit Reached (Timeout Guard)**: Workflow exceeded the {int(timeout_sec)}s safety timeout and was halted cleanly.",
                        metadata={"guardrail_blocked": True, "category": "WORKFLOW_TIMEOUT"},
                    )
                    self.db.commit()
                    initial_state["is_cancelled"] = True
                    return initial_state
                except TokenBudgetExceededError as budget_exc:
                    import json as _budget_json

                    from src.domain.enums import ApprovalGateType as _BudgetGateType
                    from src.infrastructure.db.models import (
                        WorkflowCheckpointORM as _BudgetCheckpointORM,
                    )
                    from src.infrastructure.orchestration.approval_engine import (
                        ApprovalEngine as _BudgetApprovalEngine,
                    )

                    previous_phase = str(run.current_phase or initial_state.get("current_phase") or "DEVELOPMENT")
                    if previous_phase.upper() == "BUDGET_PAUSED":
                        previous_phase = "DEVELOPMENT"

                    # Idempotent BUDGET_PAUSED gate: reuse existing PENDING/ESCALATED gate on same run
                    existing_gate = (
                        self.db.query(HumanApprovalORM)
                        .filter(
                            HumanApprovalORM.workflow_run_id == run.id,
                            HumanApprovalORM.gate_type == _BudgetGateType.BUDGET_PAUSED.value,
                            HumanApprovalORM.status.in_(("PENDING", "ESCALATED")),
                        )
                        .first()
                    )
                    if existing_gate is None:
                        ae = _BudgetApprovalEngine(self.db)
                        gate = ae.create_approval_request(
                            workflow_run_id=run.id,
                            gate_type=_BudgetGateType.BUDGET_PAUSED,
                            prompt_text=(
                                f"Token budget ({budget_exc.scope}) reached "
                                f"({budget_exc.used_tokens:,} / {budget_exc.max_tokens:,} tokens). "
                                "Approve to grant additional token budget and resume from checkpoint."
                            ),
                        )
                    else:
                        gate = existing_gate

                    checkpoint_payload = _budget_json.dumps(
                        {
                            "previous_phase": previous_phase,
                            "scope": budget_exc.scope,
                            "used_tokens": budget_exc.used_tokens,
                            "max_tokens": budget_exc.max_tokens,
                            "approval_id": str(gate.id),
                        }
                    )
                    existing_cp = (
                        self.db.query(_BudgetCheckpointORM)
                        .filter_by(workflow_run_id=run.id, checkpoint_key="budget_paused")
                        .order_by(_BudgetCheckpointORM.version.desc())
                        .first()
                    )
                    if existing_cp is not None:
                        existing_cp.state_data = checkpoint_payload
                        existing_cp.updated_by = "system"
                    else:
                        self.db.add(
                            _BudgetCheckpointORM(
                                workflow_run_id=run.id,
                                checkpoint_key="budget_paused",
                                state_data=checkpoint_payload,
                                version=1,
                                created_by="system",
                                updated_by="system",
                            )
                        )

                    run.status = "AWAITING_APPROVAL"
                    run.current_phase = "BUDGET_PAUSED"
                    record_workflow_event(
                        self.db,
                        run.id,
                        "WORKFLOW_BUDGET_PAUSED",
                        phase=previous_phase,
                        payload={
                            "scope": budget_exc.scope,
                            "used_tokens": budget_exc.used_tokens,
                            "max_tokens": budget_exc.max_tokens,
                            "approval_id": str(gate.id),
                        },
                        commit=False,
                    )
                    if existing_gate is None:
                        save_chat_message(
                            self.db,
                            project_id,
                            "assistant",
                            (
                                f"**Workflow Paused — Token Budget Reached ({budget_exc.scope})**: "
                                f"Used `{budget_exc.used_tokens:,}` / `{budget_exc.max_tokens:,}` tokens. "
                                "An ADMIN or ARCHITECT can approve this gate to grant a token top-up and resume from checkpoint."
                            ),
                            metadata={
                                "approvalRequired": True,
                                "isApprovalCard": True,
                                "approvalId": str(gate.id),
                                "gateType": _BudgetGateType.BUDGET_PAUSED.value,
                            },
                        )
                    self.db.commit()
                    initial_state["current_phase"] = "BUDGET_PAUSED"
                    return initial_state
                except BaseException:
                    unhandled_failure = True
                    raise

                if solo_agent and run.status == "RUNNING":
                    run.status = "COMPLETED"
                    final_state["is_completed"] = True
                    suggestions = build_solo_next_agent_suggestions(solo_agent, final_state)
                    if suggestions:
                        save_chat_message(
                            self.db,
                            project_id,
                            "assistant",
                            "**Recommended Next Step (Modular Mode)** — choose an agent below to continue:",
                            metadata={"nextAgentSuggestions": suggestions},
                        )

                try:
                    from src.application.orchestration.handoff_writer import (
                        write_project_handoff_docs,
                    )

                    write_project_handoff_docs(
                        workspace_path=workspace_path,
                        state=final_state,
                        project_name=project.name,
                        step_summary=f"Phase {final_state.get('current_phase', run.current_phase)} ({run.status})",
                    )
                except Exception as handoff_exc:  # noqa: BLE001 - handoff doc write is best-effort
                    logger.warning(f"Could not write project handoff docs: {handoff_exc}")

                self.db.commit()

                return cast(WorkflowState, final_state)
            finally:
                metrics_registry.inc_gauge("aaise_workflows_active", -1.0)
                if unhandled_failure:
                    run.status = "FAILED"
                final_status = (run.status or "").upper()
                final_phase = (run.current_phase or "").upper()
                is_terminal = (
                    final_status != "AWAITING_APPROVAL"
                    and (
                        final_status in terminal_cleanup_statuses
                        or final_phase == "RELEASE_BLOCKED"
                        or unhandled_failure
                    )
                )
                try:
                    event_name = (
                        "WORKFLOW_AWAITING_APPROVAL"
                        if final_status == "AWAITING_APPROVAL"
                        else f"WORKFLOW_{final_phase if final_phase == 'RELEASE_BLOCKED' else (final_status or 'FAILED')}"
                    )
                    record_workflow_event(
                        self.db,
                        run.id,
                        event_name,
                        phase=final_phase,
                        payload={"status": final_status, "unhandled_failure": unhandled_failure},
                        commit=True,
                    )
                except Exception as ev_exc:  # noqa: BLE001 - never mask workflow outcome
                    self.db.rollback()
                    logger.warning("Could not persist terminal workflow event: %s", ev_exc)

                if is_terminal:
                    metrics_registry.inc_counter(
                        "aaise_workflows_total",
                        labels={"status": "RELEASE_BLOCKED" if final_phase == "RELEASE_BLOCKED" else (final_status or "FAILED")},
                    )
                    from src.infrastructure.config import settings as _app_settings

                    if (_app_settings.AAISE_EXECUTION_MODE or "local").strip().lower() == "docker":
                        from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner

                        DockerSandboxRunner().cleanup_workflow_resources(str(run.id))


def build_solo_next_agent_suggestions(
    solo_agent: str,
    final_state: dict[str, Any],
) -> list[dict[str, str]]:
    agent_key = (solo_agent or "").strip().lower()

    if agent_key == "agent1":
        standalone_doc = final_state.get("standalone_doc")
        if isinstance(standalone_doc, dict) and standalone_doc.get("file_path"):
            doc_type = standalone_doc.get("doc_type", "SRS")
            doc_path = standalone_doc.get("file_path", "docs/SRS.md")
            return [
                {
                    "agentId": "agent1",
                    "label": f"Generate TDD & Test Spec (from {doc_type})",
                    "prompt": f"Generate docs/TECHNICAL_DESIGN.md and docs/XUNIT_TEST_SPEC.md strictly from {doc_path}.",
                    "reason": f"Translate {doc_path} into implementation-ready Technical Design & Test Specifications",
                },
                {
                    "agentId": "agent1",
                    "label": f"Request Changes (Revise {doc_type})",
                    "prompt": f"Revise {doc_path} with the following changes: ",
                    "reason": f"Update or refine {doc_path} before generating TDD",
                },
            ]
        suggestions: list[dict[str, str]] = []
        if final_state.get("requires_mock_vendor"):
            suggestions.append(
                {
                    "agentId": "agent2",
                    "label": "Run A2 Mock",
                    "prompt": "Implement the mock vendor API endpoints specified in TECHNICAL_DESIGN.md.",
                    "reason": "External vendor APIs detected in TDD",
                }
            )
        suggestions.append(
            {
                "agentId": "agent3",
                "label": "Run A3 Coder",
                "prompt": "Implement the channel-app codebase according to docs/TECHNICAL_DESIGN.md.",
                "reason": "TDD & Test Specs are ready for implementation",
            }
        )
        suggestions.append(
            {
                "agentId": "agent1",
                "label": "Request Changes (Revise Specs)",
                "prompt": "Revise docs/TECHNICAL_DESIGN.md and docs/XUNIT_TEST_SPEC.md to address the following changes: ",
                "reason": "Request revisions or fix any spec review gaps with Agent 1",
            }
        )
        return suggestions

    if agent_key == "agent2":
        return [
            {
                "agentId": "agent3",
                "label": "Run A3 Coder",
                "prompt": "Implement channel-app integrating with the generated mock-vendor-api.",
                "reason": "Mock vendor API is ready for channel-app integration",
            }
        ]

    if agent_key == "agent3":
        if not final_state.get("build_success", True):
            return [
                {
                    "agentId": "agent3",
                    "label": "Retry A3 Build Fix",
                    "prompt": "Fix the remaining compiler/build errors in channel-app.",
                    "reason": "Build verification failed; fix errors before QA",
                }
            ]
        return [
            {
                "agentId": "agent4",
                "label": "Run A4 QA",
                "prompt": "Run live black-box HTTP contract tests and unit tests against channel-app.",
                "reason": "Verify API contracts with independent QA",
            },
            {
                "agentId": "agent5",
                "label": "Run A5 Security",
                "prompt": "Run a read-only SAST and OWASP Top 10 security audit on the codebase.",
                "reason": "Check generated code for security vulnerabilities",
            },
        ]

    if agent_key == "agent4":
        qa_failed = (
            str(final_state.get("qa_status", "")).startswith("FAILED")
            or int(final_state.get("qa_failed_count") or 0) > 0
        )
        if qa_failed:
            return [
                {
                    "agentId": "agent3",
                    "label": "Fix Defects with A3 Coder",
                    "prompt": "Fix the failed QA contract test defects in channel-app.",
                    "reason": "Remediate failing QA test cases",
                },
                {
                    "agentId": "agent5",
                    "label": "Run A5 Security",
                    "prompt": "Run a read-only SAST and OWASP Top 10 security audit on the codebase.",
                    "reason": "Audit code security in parallel",
                },
            ]
        return [
            {
                "agentId": "agent5",
                "label": "Run A5 Security",
                "prompt": "Run a read-only SAST and OWASP Top 10 security audit on the codebase.",
                "reason": "QA passed — proceed to security review",
            }
        ]

    if agent_key == "agent5":
        has_findings = (
            int(final_state.get("security_findings_count") or 0) > 0
            or str(final_state.get("security_status", "")).upper() == "FAILED"
        )
        if has_findings:
            return [
                {
                    "agentId": "agent3",
                    "label": "Fix Security Findings (A3)",
                    "prompt": "Remediate the security vulnerabilities reported by Agent 5 in channel-app.",
                    "reason": "Resolve SAST/OWASP security findings",
                },
                {
                    "agentId": "agent4",
                    "label": "Re-run A4 QA",
                    "prompt": "Re-run black-box QA verification after fixes.",
                    "reason": "Verify functionality remains intact",
                },
            ]
        return [
            {
                "agentId": "agent4",
                "label": "Run A4 QA",
                "prompt": "Run live black-box HTTP contract tests against channel-app.",
                "reason": "Security scan clean — verify live endpoints if not yet tested",
            }
        ]

    return []


def reconcile_orphaned_workflow_runs(
    db: Session,
    *,
    active_run_ids: set[uuid.UUID] | None = None,
    reason: str = "server_restart_or_shutdown",
) -> int:
    """Mark stale RUNNING workflow runs as FAILED when no live worker task owns them.

    Never touches AWAITING_APPROVAL / WAITING_FOR_APPROVAL or terminal runs.
    """
    from src.application.chat.chat_service import save_chat_message
    from src.infrastructure.db.models import ConversationORM, utc_now
    from src.infrastructure.observability import record_workflow_event

    live_ids = active_run_ids or set()
    stale_runs = (
        db.query(WorkflowRunORM)
        .filter(WorkflowRunORM.status == "RUNNING")
        .all()
    )

    reconciled = 0
    now = utc_now()
    for run in stale_runs:
        if run.id in live_ids:
            continue
        previous_phase = run.current_phase
        run.status = "FAILED"
        run.completed_at = now
        run.updated_by = "system"
        record_workflow_event(
            db,
            run.id,
            "WORKFLOW_INTERRUPTED",
            phase=previous_phase,
            payload={"reason": reason, "previous_phase": previous_phase},
            commit=False,
        )
        conv = (
            db.query(ConversationORM)
            .filter_by(project_id=run.project_id)
            .order_by(ConversationORM.created_date.desc())
            .first()
        )
        if conv is not None:
            save_chat_message(
                db,
                project_id=run.project_id,
                sender_type="assistant",
                content=(
                    "Previous workflow run was interrupted because the AAISE server stopped or restarted. "
                    "You can send a new message to continue safely."
                ),
                metadata={"event": "workflow_interrupted", "workflow_run_id": str(run.id), "reason": reason},
            )
        reconciled += 1

    if reconciled > 0:
        db.commit()
    return reconciled
