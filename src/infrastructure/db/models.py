import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    declared_attr,
    mapped_column,
    relationship,
    synonym,
)


class UTCDateTime(TypeDecorator[datetime]):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


LONG_TEXT = Text().with_variant(mysql.LONGTEXT(), "mysql")


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class AuditModelMixin:
    created_date: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    created_by: Mapped[str] = mapped_column(String(100), default="system", nullable=False)
    updated_date: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(100), default="system", nullable=False)

    @declared_attr
    def created_at(cls) -> Mapped[datetime]:
        return synonym("created_date")

    @declared_attr
    def updated_at(cls) -> Mapped[datetime]:
        return synonym("updated_date")


class UserORM(AuditModelMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="VIEWER")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    project_memberships: Mapped[list["ProjectMemberORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class ProjectORM(AuditModelMixin, Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    target_framework: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="ACTIVE")
    git_remote_url: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    custom_workspace_path: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True, default=None
    )

    members: Mapped[list["ProjectMemberORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )

    agent_configs: Mapped[list["ProjectAgentConfigORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    files: Mapped[list["ProjectFileORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    conversations: Mapped[list["ConversationORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    workflow_runs: Mapped[list["WorkflowRunORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    agent_tasks: Mapped[list["AgentTaskORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    git_repositories: Mapped[list["GitRepositoryORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    release_manifests: Mapped[list["GitReleaseManifestORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    test_cases: Mapped[list["TestCaseORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    test_runs: Mapped[list["TestRunORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    defects: Mapped[list["DefectORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    security_scans: Mapped[list["SecurityScanORM"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class ProjectMemberORM(AuditModelMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="DEVELOPER")

    project: Mapped["ProjectORM"] = relationship(back_populates="members")
    user: Mapped["UserORM"] = relationship(back_populates="project_memberships")


class ProjectAgentConfigORM(AuditModelMixin, Base):
    __tablename__ = "project_agent_configs"
    __table_args__ = (UniqueConstraint("project_id", "agent_type", name="uq_project_agent_type"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    agent_type: Mapped[str] = mapped_column(String(100), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    custom_system_prompt: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)

    project: Mapped["ProjectORM"] = relationship(back_populates="agent_configs")


class ProjectFileORM(AuditModelMixin, Base):
    __tablename__ = "project_files"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    file_name: Mapped[str] = mapped_column(String(260), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    file_type: Mapped[str] = mapped_column(String(50), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="files")


class ConversationORM(AuditModelMixin, Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="conversations")
    messages: Mapped[list["MessageORM"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class MessageORM(AuditModelMixin, Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    sender_type: Mapped[str] = mapped_column(String(50), nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    content: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    metadata_json: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)

    conversation: Mapped["ConversationORM"] = relationship(back_populates="messages")


class WorkflowRunORM(AuditModelMixin, Base):
    __tablename__ = "workflow_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")
    current_phase: Mapped[str] = mapped_column(String(100), nullable=False)
    iteration_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    project: Mapped["ProjectORM"] = relationship(back_populates="workflow_runs")
    events: Mapped[list["WorkflowEventORM"]] = relationship(
        back_populates="workflow_run", cascade="all, delete-orphan"
    )
    checkpoints: Mapped[list["WorkflowCheckpointORM"]] = relationship(
        back_populates="workflow_run", cascade="all, delete-orphan"
    )
    approvals: Mapped[list["HumanApprovalORM"]] = relationship(
        back_populates="workflow_run", cascade="all, delete-orphan"
    )


class WorkflowEventORM(AuditModelMixin, Base):
    __tablename__ = "workflow_events"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    event_payload: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)

    workflow_run: Mapped["WorkflowRunORM"] = relationship(back_populates="events")


class WorkflowCheckpointORM(AuditModelMixin, Base):
    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        UniqueConstraint("workflow_run_id", "checkpoint_key", "version", name="uq_run_checkpoint_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    checkpoint_key: Mapped[str] = mapped_column(String(200), nullable=False)
    state_data: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    workflow_run: Mapped["WorkflowRunORM"] = relationship(back_populates="checkpoints")


class HumanApprovalORM(AuditModelMixin, Base):
    __tablename__ = "human_approvals"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False)
    gate_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")
    prompt_text: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    reviewer_comments: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    warning_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    workflow_run: Mapped["WorkflowRunORM"] = relationship(back_populates="approvals")
    notifications: Mapped[list["NotificationORM"]] = relationship(
        back_populates="approval", cascade="all, delete-orphan"
    )


class NotificationORM(AuditModelMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("approval_id", "event_type", name="uq_notification_approval_event"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("human_approvals.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True, default=None
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="INFO")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)

    approval: Mapped["HumanApprovalORM"] = relationship(back_populates="notifications")


class SSETicketORM(AuditModelMixin, Base):
    __tablename__ = "sse_tickets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AuthBootstrapStateORM(AuditModelMixin, Base):
    __tablename__ = "auth_bootstrap_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_auth_bootstrap_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    admin_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    bootstrapped_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AgentTaskORM(AuditModelMixin, Base):
    __tablename__ = "agent_tasks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")

    project: Mapped["ProjectORM"] = relationship(back_populates="agent_tasks")
    executions: Mapped[list["AgentExecutionORM"]] = relationship(
        back_populates="agent_task", cascade="all, delete-orphan"
    )


class AgentExecutionORM(AuditModelMixin, Base):
    __tablename__ = "agent_executions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    agent_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PENDING")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    agent_task: Mapped["AgentTaskORM"] = relationship(back_populates="executions")
    llm_invocations: Mapped[list["LLMInvocationORM"]] = relationship(
        back_populates="agent_execution", cascade="all, delete-orphan"
    )
    tool_executions: Mapped[list["ToolExecutionORM"]] = relationship(
        back_populates="agent_execution", cascade="all, delete-orphan"
    )


class LLMInvocationORM(AuditModelMixin, Base):
    __tablename__ = "llm_invocations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    agent_execution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_executions.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_message: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)
    invoked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    agent_execution: Mapped["AgentExecutionORM"] = relationship(back_populates="llm_invocations")
    token_usage: Mapped["TokenUsageORM"] = relationship(
        back_populates="llm_invocation", uselist=False, cascade="all, delete-orphan"
    )


class TokenUsageORM(AuditModelMixin, Base):
    __tablename__ = "token_usage"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    llm_invocation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("llm_invocations.id", ondelete="CASCADE"), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, default=None, nullable=True)

    llm_invocation: Mapped["LLMInvocationORM"] = relationship(back_populates="token_usage")


class ToolExecutionORM(AuditModelMixin, Base):
    __tablename__ = "tool_executions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    agent_execution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_executions.id", ondelete="CASCADE"), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    input_arguments: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    output_result: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    exit_code: Mapped[int] = mapped_column(Integer, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    agent_execution: Mapped["AgentExecutionORM"] = relationship(back_populates="tool_executions")


class GitRepositoryORM(AuditModelMixin, Base):
    __tablename__ = "git_repositories"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    repo_type: Mapped[str] = mapped_column(String(50), nullable=False)
    local_path: Mapped[str] = mapped_column(String(1000), nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="git_repositories")


class GitReleaseManifestORM(AuditModelMixin, Base):
    __tablename__ = "git_release_manifests"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    release_tag: Mapped[str] = mapped_column(String(100), nullable=False)
    channel_commit_hash: Mapped[str] = mapped_column(String(40), nullable=False)
    mock_commit_hash: Mapped[str | None] = mapped_column(String(40), nullable=True)
    test_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("test_runs.id", ondelete="SET NULL"), nullable=True)
    security_scan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("security_scans.id", ondelete="SET NULL"), nullable=True)
    build_status: Mapped[str] = mapped_column(String(50), nullable=False, default="NOT_RUN")
    build_evidence: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True, default=None)
    qa_status: Mapped[str] = mapped_column(String(50), nullable=False, default="NOT_RUN")
    qa_bypass_reason: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    security_status: Mapped[str] = mapped_column(String(50), nullable=False, default="NOT_RUN")
    security_bypass_reason: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)
    approved_by: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)

    project: Mapped["ProjectORM"] = relationship(back_populates="release_manifests")


class TestCaseORM(AuditModelMixin, Base):
    __tablename__ = "test_cases"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    test_key: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(500), nullable=False)
    http_method: Mapped[str] = mapped_column(String(10), nullable=False)
    expected_status: Mapped[int] = mapped_column(Integer, nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="test_cases")
    results: Mapped[list["TestResultORM"]] = relationship(
        back_populates="test_case", cascade="all, delete-orphan"
    )


class TestRunORM(AuditModelMixin, Base):
    __tablename__ = "test_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflow_runs.id", ondelete="SET NULL"), index=True, nullable=True)
    execution_type: Mapped[str] = mapped_column(String(50), nullable=False)
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PASSED")
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="test_runs")
    results: Mapped[list["TestResultORM"]] = relationship(
        back_populates="test_run", cascade="all, delete-orphan"
    )


class TestResultORM(AuditModelMixin, Base):
    __tablename__ = "test_results"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    test_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False)
    test_case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    actual_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[str | None] = mapped_column(LONG_TEXT, nullable=True)

    test_run: Mapped["TestRunORM"] = relationship(back_populates="results")
    test_case: Mapped["TestCaseORM"] = relationship(back_populates="results")


class DefectORM(AuditModelMixin, Base):
    __tablename__ = "defects"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    assigned_agent: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="OPEN", nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="defects")


class SecurityScanORM(AuditModelMixin, Base):
    __tablename__ = "security_scans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflow_runs.id", ondelete="SET NULL"), index=True, nullable=True)
    scanner_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="PASSED")
    scanned_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    project: Mapped["ProjectORM"] = relationship(back_populates="security_scans")
    findings: Mapped[list["SecurityFindingORM"]] = relationship(
        back_populates="security_scan", cascade="all, delete-orphan"
    )


class SecurityFindingORM(AuditModelMixin, Base):
    __tablename__ = "security_findings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    security_scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("security_scans.id", ondelete="CASCADE"), nullable=False)
    severity: Mapped[str] = mapped_column(String(50), nullable=False)
    vulnerability_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_repo: Mapped[str] = mapped_column(String(50), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    line_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    remediation_advice: Mapped[str] = mapped_column(LONG_TEXT, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="OPEN", nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    security_scan: Mapped["SecurityScanORM"] = relationship(back_populates="findings")


class TokenBudgetLedgerORM(AuditModelMixin, Base):
    __tablename__ = "token_budget_ledger"

    scope_key: Mapped[str] = mapped_column(String(120), primary_key=True)
    limit_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    used_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reserved_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    approved_bonus_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
