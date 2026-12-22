from typing import Any, TypedDict


class WorkflowState(TypedDict, total=False):
    # Core Identifiers
    project_id: str
    workflow_run_id: str
    workspace_path: str
    target_framework: str
    user_requirement: str

    # Dynamic Agent Topology (Enabled/Disabled flags)
    enabled_agents: dict[str, bool]
    requires_mock_vendor: bool

    # Artifacts & Repositories
    tdd_path: str | None
    xunit_spec_path: str | None
    channel_repo_path: str | None
    mock_repo_path: str | None

    # Git Hashes & Build Verification Evidence
    channel_commit_hash: str | None
    mock_commit_hash: str | None
    release_tag: str | None
    build_success: bool
    build_evidence: str | None

    # QA & Defect Tracking
    qa_status: str  # PASSED, FAILED, SKIPPED
    qa_passed_count: int
    qa_failed_count: int
    active_defects: list[dict[str, Any]]
    defect_remediation_count: int

    # Security Tracking
    security_status: str  # PASSED, FAILED, NOT_SCANNED
    security_findings_count: int

    # Human-in-the-Loop Approval Gates
    spec_approved: bool
    spec_approval_comments: str | None
    mock_approved: bool
    mock_approval_comments: str | None
    code_approved: bool
    code_approval_comments: str | None
    qa_approved: bool
    qa_approval_comments: str | None
    security_approved: bool
    security_approval_comments: str | None
    release_approved: bool
    release_approval_comments: str | None

    # Workflow Execution State
    current_phase: str
    iteration: int
    is_completed: bool
    is_cancelled: bool
    error: str | None

    # Incremental Subsystem / Extension Tracking
    is_incremental: bool
    target_subsystem: str  # e.g. "channel-app", "frontend"
    subsystem_framework: str | None
    solo_agent: str | None  # "agent1".."agent5" for independent single-agent runs
    standalone_doc: dict[str, Any] | None
