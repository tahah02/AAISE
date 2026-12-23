import inspect
import logging
from abc import ABC, abstractmethod
from typing import Any, Literal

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
        output_type: Literal["chat", "spec", "code", "diagnostic"] | None = None,
    ) -> LLMResponse:
        resolved_config = self.resolver.resolve_agent_config(
            session=self.db,
            project_id=context.project_id,
            agent=self.agent_type,
        )
        from src.application.guardrails.limits import ExecutionLimitsGuard
        from src.application.guardrails.output_guardrail import (
            OutputGuardrailService,
            OutputSafetyError,
        )
        from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService
        from src.application.guardrails.tool_gate import ToolGatePolicy

        ExecutionLimitsGuard.check_token_budget(self.db, context.project_id)
        allowed_tools = ToolGatePolicy.filter_allowed_tools(self.agent_type, tools or [])
        adapter = resolved_config.adapter

        # Central pre-LLM injection gate across multi-turn & direct agent user messages
        pre_guard = PreLLMGuardrailService.get_instance()
        for msg in messages:
            role = msg.role if isinstance(msg, LLMMessage) else (msg.get("role") if isinstance(msg, dict) else None)
            content = msg.content if isinstance(msg, LLMMessage) else (msg.get("content") if isinstance(msg, dict) else None)
            if role == "user" and isinstance(content, str) and content.strip():
                inj_res = await pre_guard.evaluate_semantic_injection(content)
                if not inj_res.passed:
                    raise OutputSafetyError(
                        inj_res.refusal_message or "Blocked by pre-LLM injection guardrail.",
                        matched_rule=str(inj_res.audit_metadata.get("rule") or inj_res.rejection_category),
                    )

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

        from src.infrastructure.observability import get_workflow_run_id

        raw_run_id = (
            context.additional_metadata.get("workflow_run_id")
            if isinstance(context.additional_metadata, dict)
            else None
        )
        effective_run_id = str(raw_run_id) if raw_run_id else get_workflow_run_id()

        request = LLMRequest(
            provider=resolved_config.provider,
            model=resolved_config.model,
            fallback_provider=resolved_config.fallback_provider,
            fallback_model=resolved_config.fallback_model,
            agent_key=agent_key,
            workflow_run_id=effective_run_id,
            messages=effective_messages,
            temperature=temperature,
            max_tokens=effective_max_tokens,
            tools=allowed_tools,
            response_schema=response_schema,
        )

        # Atomic check-and-reserve before LLM call; always reconcile in finally
        estimated_tokens = max(
            1,
            sum(len(m.content or "") // 4 for m in effective_messages if isinstance(m, LLMMessage))
            + min(effective_max_tokens, 4096),
        )
        reserved = ExecutionLimitsGuard.reserve_token_budget(self.db, context.project_id, estimated_tokens)
        actual_tokens = 0
        try:
            if isinstance(self.resolver, LLMProviderResolver) and inspect.iscoroutinefunction(
                self.resolver.execute_request
            ):
                response = await self.resolver.execute_request(resolved_config, request)
            else:
                response = await adapter.complete(request)
            actual_tokens = int(response.usage.total_tokens) if getattr(response, "usage", None) else 0
        except Exception:
            if reserved > 0:
                ExecutionLimitsGuard.reconcile_token_reservation(self.db, context.project_id, reserved, 0)
            raise
        if reserved > 0:
            ExecutionLimitsGuard.reconcile_token_reservation(self.db, context.project_id, reserved, actual_tokens)

        # Central output-type-aware leakage/safety validation before returning to agents/DB/SSE
        if response.content:
            effective_output_type = output_type
            if effective_output_type is None:
                if self.agent_type in (AgentType.MAIN_CODING, AgentType.MOCK_DEVELOPER):
                    effective_output_type = "code"
                elif self.agent_type == AgentType.DOC_REVIEWER:
                    effective_output_type = "spec"
                else:
                    effective_output_type = "diagnostic"
            validated_content = OutputGuardrailService.validate_agent_output(
                response.content, output_type=effective_output_type
            )
            if validated_content != response.content:
                response = response.model_copy(update={"content": validated_content})
        if self.tracker and context.agent_execution_id:
            try:
                self.tracker.record_invocation(
                    agent_execution_id=context.agent_execution_id,
                    provider=response.provider,
                    model_name=response.model,
                    latency_ms=response.latency_ms,
                    success=True,
                    response=response,
                )
            except Exception as e:  # noqa: BLE001 - token tracking must not fail agent execution
                logger.warning(f"Could not track tokens for {self.agent_type}: {e}")
        return response
