import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.guardrails.limits import ExecutionLimitsGuard, TokenBudgetExceededError
from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    Base,
    LLMInvocationORM,
    ProjectORM,
    TokenUsageORM,
)


@pytest.fixture
def limits_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    project = ProjectORM(name="Budget Test Project", target_framework="DOTNET_CSHARP")
    session.add(project)
    session.flush()
    task = AgentTaskORM(project_id=project.id, agent_name="Agent 3", task_type="DEVELOPMENT")
    session.add(task)
    session.flush()
    execution = AgentExecutionORM(agent_task_id=task.id)
    session.add(execution)
    session.commit()
    yield session, project, execution
    session.close()


def _seed_usage(session, execution_id: uuid.UUID, total_tokens: int, cost_usd: float):
    inv = LLMInvocationORM(
        agent_execution_id=execution_id,
        provider="openai",
        model_name="gpt-4o",
        latency_ms=100,
        success=True,
    )
    session.add(inv)
    session.flush()
    usage = TokenUsageORM(
        llm_invocation_id=inv.id,
        prompt_tokens=total_tokens // 2,
        completion_tokens=total_tokens - (total_tokens // 2),
        total_tokens=total_tokens,
        estimated_cost_usd=cost_usd,
    )
    session.add(usage)
    session.commit()


def test_budget_guard_allows_execution_under_limits(limits_db):
    session, project, execution = limits_db
    _seed_usage(session, execution.id, total_tokens=10_000, cost_usd=0.05)

    snap = ExecutionLimitsGuard.check_token_budget(
        session, project.id, max_tokens=100_000, max_cost_usd=5.0
    )
    assert snap.used_tokens == 10_000
    assert snap.used_cost_usd == 0.05
    assert snap.token_ratio == pytest.approx(0.1)


def test_budget_guard_blocks_when_token_limit_exceeded(limits_db):
    session, project, execution = limits_db
    _seed_usage(session, execution.id, total_tokens=50_000, cost_usd=0.10)

    with pytest.raises(TokenBudgetExceededError) as exc_info:
        ExecutionLimitsGuard.check_token_budget(
            session, project.id, max_tokens=40_000, max_cost_usd=5.0
        )
    assert "Token budget limit exceeded" in str(exc_info.value)
    assert exc_info.value.used_tokens == 50_000


def test_budget_guard_blocks_when_cost_limit_exceeded(limits_db):
    session, project, execution = limits_db
    _seed_usage(session, execution.id, total_tokens=20_000, cost_usd=2.50)

    with pytest.raises(TokenBudgetExceededError) as exc_info:
        ExecutionLimitsGuard.check_token_budget(
            session, project.id, max_tokens=500_000, max_cost_usd=2.0
        )
    assert "Cost budget limit exceeded" in str(exc_info.value)
    assert exc_info.value.used_cost_usd == 2.50


def test_limits_config_bounds_from_env(monkeypatch):
    monkeypatch.setenv("AAISE_GRAPH_RECURSION_LIMIT", "30")
    monkeypatch.setenv("AAISE_WORKFLOW_TIMEOUT_SECONDS", "600")
    assert ExecutionLimitsGuard.get_graph_recursion_limit() == 30
    assert ExecutionLimitsGuard.get_workflow_timeout_seconds() == 600.0
