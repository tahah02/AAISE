import logging
from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy.orm import Session

from src.domain.enums import AgentType
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult, IAgent
from src.ports.llm_gateway import LLMMessage, LLMRequest, LLMResponse, ToolDefinition

logger = logging.getLogger(__name__)


class BaseAgent(ABC, IAgent):
    def __init__(
        self,
        agent_type: AgentType,
        resolver: LLMProviderResolver,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        self.agent_type = agent_type
        self.resolver = resolver
        self.tracker = tracker
        self.db = db

    @abstractmethod
    def get_system_prompt(self, context: AgentContext) -> str:
        ...

    @abstractmethod
    def get_tools(self) -> list[ToolDefinition]:
        ...

    @abstractmethod
    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        ...

    def build_initial_messages(self, context: AgentContext, input_text: str) -> list[LLMMessage]:
        return [
            LLMMessage(role="system", content=self.get_system_prompt(context)),
            LLMMessage(role="user", content=input_text),
        ]

    async def execute_llm(
        self,
        context: AgentContext,
        messages: list[Any],
        temperature: float = 0.2,
        max_tokens: int | None = None,
        tools: list[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        resolved_config = self.resolver.resolve_agent_config(
            session=self.db,
            project_id=context.project_id,
            agent=self.agent_type,
        )
        from src.application.guardrails.limits import ExecutionLimitsGuard
        from src.application.guardrails.tool_gate import ToolGatePolicy

        ExecutionLimitsGuard.check_token_budget(self.db, context.project_id)
        allowed_tools = ToolGatePolicy.filter_allowed_tools(self.agent_type, tools or [])
        adapter = resolved_config.adapter

        effective_messages = list(messages)
        custom_prompt = (resolved_config.custom_system_prompt or "").strip()
        if custom_prompt:
            applied = False
            for idx, msg in enumerate(effective_messages):
                if isinstance(msg, LLMMessage) and msg.role == "system":
                    effective_messages[idx] = msg.model_copy(
                        update={"content": f"{msg.content}\n\n[Project Custom Instructions]:\n{custom_prompt}"}
                    )
                    applied = True
                    break
            if not applied:
                effective_messages.insert(0, LLMMessage(role="system", content=custom_prompt))

        agent_key_map = {
            AgentType.DOC_REVIEWER: "AGENT_1",
            AgentType.MOCK_DEVELOPER: "AGENT_2",
            AgentType.MAIN_CODING: "AGENT_3",
            AgentType.QA_ENGINEER: "AGENT_4",
            AgentType.SECURITY_REVIEWER: "AGENT_5",
        }
        agent_key = agent_key_map.get(self.agent_type)
        if max_tokens is None:
            from src.infrastructure.config import settings
            effective_max_tokens = settings.llm_config.get_agent_max_tokens(agent_key)
        else:
            effective_max_tokens = max_tokens

        request = LLMRequest(
            provider=resolved_config.provider,
            model=resolved_config.model,
            fallback_provider=resolved_config.fallback_provider,
            fallback_model=resolved_config.fallback_model,
            agent_key=agent_key,
            messages=effective_messages,
            temperature=temperature,
            max_tokens=effective_max_tokens,
            tools=allowed_tools,
            response_schema=response_schema,
        )
        response = await adapter.complete(request)
        if self.tracker and context.agent_execution_id:
            try:
                self.tracker.record_invocation(
                    agent_execution_id=context.agent_execution_id,
                    provider=resolved_config.provider,
                    model_name=resolved_config.model,
                    latency_ms=response.latency_ms,
                    success=True,
                    response=response,
                )
            except Exception as e:  # noqa: BLE001 - token tracking must not fail agent execution
                logger.warning(f"Could not track tokens for {self.agent_type}: {e}")
        return response
