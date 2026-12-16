import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.application.guardrails.limits import ExecutionLimitsGuard
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, LLMProvider
from src.infrastructure.config import settings
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMResponse, TokenUsage


class _DummyAgent(BaseAgent):
    def get_system_prompt(self, context: AgentContext) -> str:
        return "system"

    def get_tools(self):
        return []

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        return AgentResult(success=True, output="")


def test_llm_config_loads_centralized_token_limits():
    cfg = settings.load_llm_config()
    assert cfg.token_limits.default_max_tokens == 16000
    assert cfg.token_limits.spec_critic_max_tokens == 8192
    assert cfg.token_limits.gemini3_min_output_tokens == 65536
    assert cfg.token_limits.gemini3_reasoning_effort == "low"
    assert cfg.token_limits.project_max_tokens == 1_000_000_000
    assert cfg.token_limits.request_timeout_seconds == 120.0

    assert cfg.get_agent_max_tokens("AGENT_1") == 16000
    assert cfg.get_agent_max_tokens("AGENT_2") == 16000
    assert cfg.get_agent_max_tokens("AGENT_3") == 24000
    assert cfg.get_agent_max_tokens("AGENT_4") == 12000
    assert cfg.get_agent_max_tokens("AGENT_5") == 8192
    assert cfg.get_agent_max_tokens("UNKNOWN_AGENT") == cfg.token_limits.default_max_tokens
    assert cfg.get_agent_max_tokens(None) == cfg.token_limits.default_max_tokens


def test_execution_limits_guard_reads_central_config_and_env_override(monkeypatch):
    monkeypatch.delenv("AAISE_MAX_PROJECT_TOKENS", raising=False)
    assert ExecutionLimitsGuard.get_max_project_tokens() == settings.llm_config.token_limits.project_max_tokens

    monkeypatch.setenv("AAISE_MAX_PROJECT_TOKENS", "500000")
    assert ExecutionLimitsGuard.get_max_project_tokens() == 500000


@pytest.mark.asyncio
async def test_base_agent_execute_llm_resolves_central_max_tokens():
    adapter = MagicMock()
    adapter.complete = AsyncMock(
        return_value=LLMResponse(
            content="ok",
            model="gemini-3-flash-preview",
            provider=LLMProvider.GEMINI,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            latency_ms=10.0,
        )
    )
    resolved = MagicMock()
    resolved.provider = LLMProvider.GEMINI
    resolved.model = "gemini-3-flash-preview"
    resolved.fallback_provider = None
    resolved.fallback_model = None
    resolved.custom_system_prompt = None
    resolved.adapter = adapter

    resolver = MagicMock()
    resolver.resolve_agent_config.return_value = resolved

    agent = _DummyAgent(agent_type=AgentType.MAIN_CODING, resolver=resolver)
    ctx = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=".",
    )

    await agent.execute_llm(ctx, [{"role": "user", "content": "hi"}])
    sent_request = adapter.complete.call_args.args[0]
    assert sent_request.max_tokens == settings.llm_config.get_agent_max_tokens("AGENT_3")

    await agent.execute_llm(ctx, [{"role": "user", "content": "hi"}], max_tokens=4321, response_schema={"type": "object"})
    override_request = adapter.complete.call_args.args[0]
    assert override_request.max_tokens == 4321
    assert override_request.response_schema == {"type": "object"}
