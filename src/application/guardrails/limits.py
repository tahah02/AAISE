import os
import threading
import uuid
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    LLMInvocationORM,
    TokenBudgetLedgerORM,
    TokenUsageORM,
)

DEFAULT_MAX_PROJECT_TOKENS = 1_000_000_000
DEFAULT_MAX_PROJECT_COST_USD = 5.0
DEFAULT_GRAPH_RECURSION_LIMIT = 25
DEFAULT_WORKFLOW_TIMEOUT_SECONDS = 900.0
GLOBAL_BUDGET_SCOPE_KEY = "global"

_SQLITE_LEDGER_LOCK = threading.Lock()


class TokenBudgetExceededError(RuntimeError):
    def __init__(
        self,
        message: str,
        used_tokens: int = 0,
        max_tokens: int = DEFAULT_MAX_PROJECT_TOKENS,
        used_cost_usd: float = 0.0,
        max_cost_usd: float = DEFAULT_MAX_PROJECT_COST_USD,
        scope: str = "project",
    ) -> None:
        super().__init__(message)
        self.used_tokens = used_tokens
        self.max_tokens = max_tokens
        self.used_cost_usd = used_cost_usd
        self.max_cost_usd = max_cost_usd
        self.scope = scope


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
    def get_max_global_tokens() -> int:
        env_val = os.getenv("AAISE_MAX_GLOBAL_TOKENS")
        if env_val is not None:
            try:
                return max(0, int(env_val))
            except ValueError:
                pass
        try:
            from src.infrastructure.config import settings

            return max(0, int(settings.AAISE_MAX_GLOBAL_TOKENS))
        except (ImportError, AttributeError):
            return 0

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
                scope="project",
            )
        return snap

    @staticmethod
    def _project_scope_key(project_id: uuid.UUID | str) -> str:
        p_uuid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
        return f"project:{p_uuid}"

    @staticmethod
    def _effective_limit(row: TokenBudgetLedgerORM, configured_base_limit: int) -> int:
        base = row.limit_tokens if row.limit_tokens > 0 else max(0, int(configured_base_limit))
        if base <= 0:
            return 0
        return base + max(0, int(row.approved_bonus_tokens))

    @staticmethod
    def _lock_ledger_row(
        db: Session,
        scope_key: str,
        initial_limit: int,
        *,
        is_sqlite: bool,
    ) -> TokenBudgetLedgerORM:
        query = db.query(TokenBudgetLedgerORM).filter_by(scope_key=scope_key)
        row = query.first() if is_sqlite else query.with_for_update().first()
        if row is not None:
            return row
        row = TokenBudgetLedgerORM(
            scope_key=scope_key,
            limit_tokens=max(0, int(initial_limit)),
            used_tokens=0,
            reserved_tokens=0,
            approved_bonus_tokens=0,
            created_by="system",
            updated_by="system",
        )
        db.add(row)
        try:
            db.flush()
            return row
        except IntegrityError:
            db.rollback()
            q2 = db.query(TokenBudgetLedgerORM).filter_by(scope_key=scope_key)
            existing = q2.first() if is_sqlite else q2.with_for_update().first()
            if existing is None:
                raise
            return existing

    @staticmethod
    def _begin_sqlite_immediate_if_idle(db: Session) -> None:
        if db.in_transaction():
            return
        sa_conn = db.connection()
        driver_conn = getattr(sa_conn.connection, "driver_connection", None)
        if driver_conn is not None and getattr(driver_conn, "in_transaction", False):
            return
        sa_conn.exec_driver_sql("BEGIN IMMEDIATE")

    @staticmethod
    def _ordered_ledger_rows(
        db: Session,
        project_id: uuid.UUID | str | None,
        *,
        global_limit: int,
        project_limit: int,
        is_sqlite: bool,
    ) -> tuple[TokenBudgetLedgerORM, TokenBudgetLedgerORM | None]:
        global_row = ExecutionLimitsGuard._lock_ledger_row(
            db, GLOBAL_BUDGET_SCOPE_KEY, global_limit, is_sqlite=is_sqlite
        )
        project_row: TokenBudgetLedgerORM | None = None
        if project_id is not None:
            project_row = ExecutionLimitsGuard._lock_ledger_row(
                db, ExecutionLimitsGuard._project_scope_key(project_id), project_limit, is_sqlite=is_sqlite
            )
        return global_row, project_row

    @staticmethod
    def reserve_token_budget(
        db: Session | None,
        project_id: uuid.UUID | str | None,
        estimated_tokens: int,
        *,
        max_project_tokens: int | None = None,
        max_global_tokens: int | None = None,
    ) -> int:
        est = max(1, int(estimated_tokens))
        if not isinstance(db, Session):
            return 0

        proj_cap = max_project_tokens if max_project_tokens is not None else ExecutionLimitsGuard.get_max_project_tokens()
        glob_cap = max_global_tokens if max_global_tokens is not None else ExecutionLimitsGuard.get_max_global_tokens()
        is_sqlite = db.get_bind().dialect.name == "sqlite"

        def _do_reserve() -> int:
            try:
                if is_sqlite:
                    ExecutionLimitsGuard._begin_sqlite_immediate_if_idle(db)
                global_row, project_row = ExecutionLimitsGuard._ordered_ledger_rows(
                    db, project_id, global_limit=glob_cap, project_limit=proj_cap, is_sqlite=is_sqlite
                )
            except OperationalError:
                return 0

            eff_global = ExecutionLimitsGuard._effective_limit(global_row, glob_cap)
            if eff_global > 0 and (global_row.used_tokens + global_row.reserved_tokens + est) > eff_global:
                db.rollback()
                raise TokenBudgetExceededError(
                    f"Global token budget exceeded ({global_row.used_tokens + global_row.reserved_tokens:,} + {est:,} > {eff_global:,} tokens). "
                    "Workflow paused awaiting budget approval.",
                    used_tokens=int(global_row.used_tokens + global_row.reserved_tokens),
                    max_tokens=eff_global,
                    scope="global",
                )

            if project_row is not None:
                eff_proj = ExecutionLimitsGuard._effective_limit(project_row, proj_cap)
                if eff_proj > 0 and (project_row.used_tokens + project_row.reserved_tokens + est) > eff_proj:
                    db.rollback()
                    raise TokenBudgetExceededError(
                        f"Project token budget exceeded ({project_row.used_tokens + project_row.reserved_tokens:,} + {est:,} > {eff_proj:,} tokens). "
                        "Workflow paused awaiting budget approval.",
                        used_tokens=int(project_row.used_tokens + project_row.reserved_tokens),
                        max_tokens=eff_proj,
                        scope="project",
                    )

            global_row.reserved_tokens = int(global_row.reserved_tokens) + est
            if project_row is not None:
                project_row.reserved_tokens = int(project_row.reserved_tokens) + est
            db.commit()
            return est

        if is_sqlite:
            with _SQLITE_LEDGER_LOCK:
                return _do_reserve()
        return _do_reserve()

    @staticmethod
    def reconcile_token_reservation(
        db: Session | None,
        project_id: uuid.UUID | str | None,
        estimated_tokens: int,
        actual_tokens: int,
        *,
        max_project_tokens: int | None = None,
        max_global_tokens: int | None = None,
    ) -> None:
        if not isinstance(db, Session) or estimated_tokens <= 0:
            return

        est = max(0, int(estimated_tokens))
        actual = max(0, int(actual_tokens))
        proj_cap = max_project_tokens if max_project_tokens is not None else ExecutionLimitsGuard.get_max_project_tokens()
        glob_cap = max_global_tokens if max_global_tokens is not None else ExecutionLimitsGuard.get_max_global_tokens()
        is_sqlite = db.get_bind().dialect.name == "sqlite"

        def _do_reconcile() -> None:
            try:
                if is_sqlite:
                    ExecutionLimitsGuard._begin_sqlite_immediate_if_idle(db)
                global_row, project_row = ExecutionLimitsGuard._ordered_ledger_rows(
                    db, project_id, global_limit=glob_cap, project_limit=proj_cap, is_sqlite=is_sqlite
                )
            except OperationalError:
                return

            global_row.reserved_tokens = max(0, int(global_row.reserved_tokens) - est)
            global_row.used_tokens = int(global_row.used_tokens) + actual
            if project_row is not None:
                project_row.reserved_tokens = max(0, int(project_row.reserved_tokens) - est)
                project_row.used_tokens = int(project_row.used_tokens) + actual
            db.commit()

            if actual > est:
                eff_global = ExecutionLimitsGuard._effective_limit(global_row, glob_cap)
                if eff_global > 0 and (global_row.used_tokens + global_row.reserved_tokens) > eff_global:
                    raise TokenBudgetExceededError(
                        f"Global token budget exceeded after completion ({global_row.used_tokens:,} / {eff_global:,} tokens). "
                        "Workflow paused awaiting budget approval.",
                        used_tokens=int(global_row.used_tokens),
                        max_tokens=eff_global,
                        scope="global",
                    )
                if project_row is not None:
                    eff_proj = ExecutionLimitsGuard._effective_limit(project_row, proj_cap)
                    if eff_proj > 0 and (project_row.used_tokens + project_row.reserved_tokens) > eff_proj:
                        raise TokenBudgetExceededError(
                            f"Project token budget exceeded after completion ({project_row.used_tokens:,} / {eff_proj:,} tokens). "
                            "Workflow paused awaiting budget approval.",
                            used_tokens=int(project_row.used_tokens),
                            max_tokens=eff_proj,
                            scope="project",
                        )

        if is_sqlite:
            with _SQLITE_LEDGER_LOCK:
                _do_reconcile()
            return
        _do_reconcile()

    @staticmethod
    def grant_budget_top_up(
        db: Session,
        project_id: uuid.UUID | str | None,
        *,
        scope: str = "project",
        grant_tokens: int | None = None,
        actor: str = "system",
    ) -> int:
        from src.infrastructure.config import settings

        grant = max(
            1,
            int(grant_tokens if grant_tokens is not None else settings.AAISE_BUDGET_APPROVAL_GRANT_TOKENS),
        )
        proj_cap = ExecutionLimitsGuard.get_max_project_tokens()
        glob_cap = ExecutionLimitsGuard.get_max_global_tokens()
        is_sqlite = db.get_bind().dialect.name == "sqlite"

        def _do_grant() -> int:
            if is_sqlite:
                ExecutionLimitsGuard._begin_sqlite_immediate_if_idle(db)
            global_row, project_row = ExecutionLimitsGuard._ordered_ledger_rows(
                db, project_id, global_limit=glob_cap, project_limit=proj_cap, is_sqlite=is_sqlite
            )
            if scope == "global" or project_row is None:
                global_row.approved_bonus_tokens = int(global_row.approved_bonus_tokens) + grant
                global_row.updated_by = actor
                new_eff = ExecutionLimitsGuard._effective_limit(global_row, glob_cap)
            else:
                project_row.approved_bonus_tokens = int(project_row.approved_bonus_tokens) + grant
                project_row.updated_by = actor
                new_eff = ExecutionLimitsGuard._effective_limit(project_row, proj_cap)
            db.commit()
            return new_eff

        if is_sqlite:
            with _SQLITE_LEDGER_LOCK:
                return _do_grant()
        return _do_grant()
