import os
import uuid
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    LLMInvocationORM,
    TokenUsageORM,
)

DEFAULT_MAX_PROJECT_TOKENS = 1_000_000_000
DEFAULT_MAX_PROJECT_COST_USD = 5.0
DEFAULT_GRAPH_RECURSION_LIMIT = 25
DEFAULT_WORKFLOW_TIMEOUT_SECONDS = 900.0


class TokenBudgetExceededError(RuntimeError):
    def __init__(
        self,
        message: str,
        used_tokens: int = 0,
        max_tokens: int = DEFAULT_MAX_PROJECT_TOKENS,
        used_cost_usd: float = 0.0,
        max_cost_usd: float = DEFAULT_MAX_PROJECT_COST_USD,
    ) -> None:
        super().__init__(message)
        self.used_tokens = used_tokens
        self.max_tokens = max_tokens
        self.used_cost_usd = used_cost_usd
        self.max_cost_usd = max_cost_usd


@dataclass(frozen=True)
class BudgetSnapshot:
    used_tokens: int
    max_tokens: int
    used_cost_usd: float
    max_cost_usd: float

    @property
    def token_ratio(self) -> float:
        return (self.used_tokens / self.max_tokens) if self.max_tokens > 0 else 0.0

    @property
    def cost_ratio(self) -> float:
        return (self.used_cost_usd / self.max_cost_usd) if self.max_cost_usd > 0 else 0.0


class ExecutionLimitsGuard:
    @staticmethod
    def get_max_project_tokens() -> int:
        env_val = os.getenv("AAISE_MAX_PROJECT_TOKENS")
        if env_val is not None:
            try:
                return int(env_val)
            except ValueError:
                pass
        try:
            from src.infrastructure.config import settings
            return settings.llm_config.token_limits.project_max_tokens
        except (ImportError, AttributeError):
            return DEFAULT_MAX_PROJECT_TOKENS

    @staticmethod
    def get_max_project_cost_usd() -> float:
        try:
            return float(os.getenv("AAISE_MAX_PROJECT_COST_USD", str(DEFAULT_MAX_PROJECT_COST_USD)))
        except ValueError:
            return DEFAULT_MAX_PROJECT_COST_USD

    @staticmethod
    def get_graph_recursion_limit() -> int:
        try:
            return max(5, int(os.getenv("AAISE_GRAPH_RECURSION_LIMIT", str(DEFAULT_GRAPH_RECURSION_LIMIT))))
        except ValueError:
            return DEFAULT_GRAPH_RECURSION_LIMIT

    @staticmethod
    def get_workflow_timeout_seconds() -> float:
        try:
            return max(30.0, float(os.getenv("AAISE_WORKFLOW_TIMEOUT_SECONDS", str(DEFAULT_WORKFLOW_TIMEOUT_SECONDS))))
        except ValueError:
            return DEFAULT_WORKFLOW_TIMEOUT_SECONDS

    @staticmethod
    def get_project_budget_snapshot(
        db: Session | None,
        project_id: uuid.UUID | str | None,
        max_tokens: int | None = None,
        max_cost_usd: float | None = None,
    ) -> BudgetSnapshot:
        cap_tokens = max_tokens if max_tokens is not None else ExecutionLimitsGuard.get_max_project_tokens()
        cap_cost = max_cost_usd if max_cost_usd is not None else ExecutionLimitsGuard.get_max_project_cost_usd()
        if db is None or project_id is None:
            return BudgetSnapshot(0, cap_tokens, 0.0, cap_cost)

        p_uuid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
        row = (
            db.query(
                func.coalesce(func.sum(TokenUsageORM.total_tokens), 0).label("total_tokens"),
                func.coalesce(func.sum(TokenUsageORM.estimated_cost_usd), 0.0).label("total_cost"),
            )
            .select_from(TokenUsageORM)
            .join(LLMInvocationORM, TokenUsageORM.llm_invocation_id == LLMInvocationORM.id)
            .join(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
            .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
            .filter(AgentTaskORM.project_id == p_uuid)
            .first()
        )
        used_tokens = int(row.total_tokens) if row else 0
        used_cost = round(float(row.total_cost), 6) if row else 0.0
        return BudgetSnapshot(used_tokens, cap_tokens, used_cost, cap_cost)

    @staticmethod
    def check_token_budget(
        db: Session | None,
        project_id: uuid.UUID | str | None,
        max_tokens: int | None = None,
        max_cost_usd: float | None = None,
    ) -> BudgetSnapshot:
        snap = ExecutionLimitsGuard.get_project_budget_snapshot(
            db=db,
            project_id=project_id,
            max_tokens=max_tokens,
            max_cost_usd=max_cost_usd,
        )
        if snap.max_tokens > 0 and snap.used_tokens >= snap.max_tokens:
            raise TokenBudgetExceededError(
                f"Token budget limit exceeded for project ({snap.used_tokens:,} / {snap.max_tokens:,} tokens). "
                "Workflow halted to prevent runaway cost.",
                used_tokens=snap.used_tokens,
                max_tokens=snap.max_tokens,
                used_cost_usd=snap.used_cost_usd,
                max_cost_usd=snap.max_cost_usd,
            )
        if snap.max_cost_usd > 0 and snap.used_cost_usd >= snap.max_cost_usd:
            raise TokenBudgetExceededError(
                f"Cost budget limit exceeded for project (${snap.used_cost_usd:.4f} / ${snap.max_cost_usd:.2f} USD). "
                "Workflow halted to prevent runaway cost.",
                used_tokens=snap.used_tokens,
                max_tokens=snap.max_tokens,
                used_cost_usd=snap.used_cost_usd,
                max_cost_usd=snap.max_cost_usd,
            )
        return snap
