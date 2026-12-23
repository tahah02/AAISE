import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.domain.enums import AgentType, LLMProvider
from src.domain.exceptions import (
    EntityNotFoundError,
    LLMError,
    LLMRateLimitError,
    ValidationError,
)
from src.infrastructure.config import settings
from src.infrastructure.db.models import ProjectAgentConfigORM
from src.infrastructure.llm.litellm_adapter import LiteLLMAdapter
from src.infrastructure.llm.ollama_adapter import OllamaAdapter
from src.infrastructure.llm.resilience import (
    ProviderCircuitBreaker,
    TokenBucketRateLimiter,
    default_circuit_breaker,
    default_rate_limiter,
    is_retryable_provider_error,
)
from src.infrastructure.logging_sanitizer import redact_sensitive_text
from src.infrastructure.observability import get_workflow_run_id, metrics_registry, trace_span
from src.ports.llm_gateway import ILLMGateway, LLMMessage, LLMRequest, LLMResponse

logger = logging.getLogger(__name__)

_RETRYABLE_ERROR_MARKERS = ("429", "500", "502", "503", "504", "timeout", "timed out", "overloaded", "unavailable", "connection")


class ResolvedAgentExecutionConfig:
    def __init__(
        self,
        project_id: uuid.UUID | None,
        agent_type: str,
        provider: LLMProvider,
        model: str,
        adapter: ILLMGateway,
        custom_system_prompt: str | None = None,
        fallback_provider: LLMProvider | None = None,
        fallback_model: str | None = None,
        fallback_adapter: ILLMGateway | None = None,
    ) -> None:
        self.project_id = project_id
        self.agent_type = agent_type
        self.provider = provider
        self.model = model
        self.adapter = adapter
        self.custom_system_prompt = custom_system_prompt
        self.fallback_provider = fallback_provider
        self.fallback_model = fallback_model
        self.fallback_adapter = fallback_adapter


class LLMProviderResolver:
    def __init__(
        self,
        litellm_adapter: ILLMGateway | None = None,
        ollama_adapter: ILLMGateway | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._rate_limiter = rate_limiter or default_rate_limiter
        self._circuit_breaker = circuit_breaker or default_circuit_breaker
        self._adapters: dict[LLMProvider, ILLMGateway] = {}
        if litellm_adapter:
            for p in (
                LLMProvider.GEMINI,
                LLMProvider.GROQ,
                LLMProvider.OPENROUTER,
                LLMProvider.ANTHROPIC,
                LLMProvider.BEDROCK,
                LLMProvider.OPENAI,
                LLMProvider.DEEPSEEK,
                LLMProvider.CUSTOM,
            ):
                self._adapters[p] = litellm_adapter
        if ollama_adapter:
            self._adapters[LLMProvider.OLLAMA] = ollama_adapter

    def _get_adapter(self, provider: LLMProvider) -> ILLMGateway:
        if provider not in self._adapters:
            if provider == LLMProvider.OLLAMA:
                self._adapters[provider] = OllamaAdapter()
            else:
                self._adapters[provider] = LiteLLMAdapter()
        return self._adapters[provider]

    def _parse_provider(self, provider_str: str) -> LLMProvider:
        try:
            return LLMProvider(provider_str.lower().strip())
        except ValueError:
            valid_providers = [p.value for p in LLMProvider]
            raise ValidationError(
                "provider",
                f"Invalid provider '{provider_str}'. Valid providers are: {valid_providers}",
            )

    def resolve_agent_config(
        self,
        session: Session | None,
        project_id: uuid.UUID | None,
        agent: AgentType | str,
    ) -> ResolvedAgentExecutionConfig:
        agent_str = agent.value if isinstance(agent, AgentType) else str(agent)
        agent_key = agent_str
        if "1" in agent_str or "Documentation" in agent_str:
            agent_key = "AGENT_1"
        elif "2" in agent_str or "Mock" in agent_str:
            agent_key = "AGENT_2"
        elif "3" in agent_str or "Main" in agent_str:
            agent_key = "AGENT_3"
        elif "4" in agent_str or "QA" in agent_str:
            agent_key = "AGENT_4"
        elif "5" in agent_str or "Security" in agent_str:
            agent_key = "AGENT_5"

        config_orm = None
        if session and project_id:
            stmt = select(ProjectAgentConfigORM).where(
                ProjectAgentConfigORM.project_id == project_id,
                or_(
                    ProjectAgentConfigORM.agent_type == agent_str,
                    ProjectAgentConfigORM.agent_type == agent_key,
                ),
            )
            config_orm = session.scalar(stmt)

        if config_orm is None:
            if session and project_id:
                raise EntityNotFoundError("ProjectAgentConfig", f"project={project_id}, agent={agent_str}")
            # Fall back directly to centralized agent_assignments in llm_config.json
            assignment = settings.llm_config.agent_assignments.get(agent_key)
            if assignment:
                provider = assignment.provider
                adapter = self._get_adapter(provider)
                fallback_adapter = None
                if assignment.fallback_provider:
                    try:
                        fallback_adapter = self._get_adapter(assignment.fallback_provider)
                    except (ValueError, KeyError):
                        fallback_adapter = None

                return ResolvedAgentExecutionConfig(
                    project_id=project_id,
                    agent_type=agent_str,
                    provider=provider,
                    model=assignment.model,
                    adapter=adapter,
                    fallback_provider=assignment.fallback_provider,
                    fallback_model=assignment.fallback_model,
                    fallback_adapter=fallback_adapter,
                )
            raise EntityNotFoundError("ProjectAgentConfig", f"project={project_id}, agent={agent_str}")

        if not config_orm.is_enabled:
            raise ValidationError(
                "agent_status",
                f"Agent '{agent_str}' is disabled for project '{project_id}'. Execution rejected.",
            )

        provider = self._parse_provider(config_orm.provider)
        adapter = self._get_adapter(provider)

        model = config_orm.model_name.strip() if config_orm.model_name else ""
        if not model:
            provider_cfg = settings.llm_config.providers.get(provider)
            if provider_cfg and provider_cfg.default_model:
                model = provider_cfg.default_model
            else:
                raise ValidationError(
                    "model_name",
                    f"No model configured for agent '{agent_str}' and no default model found in llm_config.json for provider '{provider.value}'",
                )

        fallback_provider = None
        fallback_model = None
        fallback_adapter = None
        assignment = settings.llm_config.agent_assignments.get(agent_key)
        if assignment and assignment.fallback_provider and assignment.fallback_model:
            fallback_provider = assignment.fallback_provider
            fallback_model = assignment.fallback_model
            try:
                fallback_adapter = self._get_adapter(fallback_provider)
            except (ValueError, KeyError):
                fallback_adapter = None

        return ResolvedAgentExecutionConfig(
            project_id=project_id,
            agent_type=agent_str,
            provider=provider,
            model=model,
            adapter=adapter,
            custom_system_prompt=config_orm.custom_system_prompt,
            fallback_provider=fallback_provider,
            fallback_model=fallback_model,
            fallback_adapter=fallback_adapter,
        )

    def build_agent_request(
        self,
        resolved_config: ResolvedAgentExecutionConfig,
        messages: list[LLMMessage],
        base_system_prompt: str | None = None,
        **kwargs: Any,
    ) -> LLMRequest:
        prepared_messages: list[LLMMessage] = []

        system_parts = []
        if base_system_prompt:
            system_parts.append(base_system_prompt)
        if resolved_config.custom_system_prompt:
            if base_system_prompt:
                system_parts.append(
                    f"[Project Custom Instructions (Supplementary - Mandatory Base Instructions Take Precedence)]:\n{resolved_config.custom_system_prompt}"
                )
            else:
                system_parts.append(resolved_config.custom_system_prompt)

        if system_parts:
            prepared_messages.append(LLMMessage(role="system", content="\n\n".join(system_parts)))

        prepared_messages.extend(messages)

        return LLMRequest(
            provider=resolved_config.provider,
            model=resolved_config.model,
            messages=prepared_messages,
            fallback_provider=resolved_config.fallback_provider,
            fallback_model=resolved_config.fallback_model,
            **kwargs,
        )

    def _build_failover_targets(
        self,
        resolved: ResolvedAgentExecutionConfig,
        request: LLMRequest,
    ) -> list[tuple[LLMProvider, str, ILLMGateway]]:
        targets: list[tuple[LLMProvider, str, ILLMGateway]] = [
            (request.provider, request.model, resolved.adapter)
        ]
        seen: set[tuple[LLMProvider, str]] = {(request.provider, request.model)}

        provider_cfg = settings.llm_config.providers.get(request.provider)
        same_provider_fb = provider_cfg.fallback_model if provider_cfg else None
        if same_provider_fb and (request.provider, same_provider_fb) not in seen:
            targets.append((request.provider, same_provider_fb, resolved.adapter))
            seen.add((request.provider, same_provider_fb))

        fb_provider = request.fallback_provider or resolved.fallback_provider
        fb_model = request.fallback_model or resolved.fallback_model
        if fb_provider and fb_model and (fb_provider, fb_model) not in seen:
            fb_adapter = (
                resolved.fallback_adapter
                if resolved.fallback_adapter is not None and resolved.fallback_provider == fb_provider
                else self._get_adapter(fb_provider)
            )
            targets.append((fb_provider, fb_model, fb_adapter))
            seen.add((fb_provider, fb_model))

        return targets

    @staticmethod
    def _is_retryable_error(exc: Exception) -> bool:
        return is_retryable_provider_error(exc)

    async def execute_request(
        self,
        resolved_config: ResolvedAgentExecutionConfig,
        request: LLMRequest,
        *,
        max_primary_retries: int | None = None,
        base_backoff_seconds: float = 1.0,
    ) -> LLMResponse:
        targets = self._build_failover_targets(resolved_config, request)
        retries = request.max_retries if max_primary_retries is None else max_primary_retries
        last_exc: Exception | None = None
        effective_run_id = request.workflow_run_id or get_workflow_run_id()
        agent_label = request.agent_key or resolved_config.agent_type

        with trace_span(
            "llm.complete",
            attributes={
                "agent": agent_label,
                "provider": request.provider.value,
                "model": request.model,
            },
            workflow_run_id=effective_run_id,
        ) as span:
            for idx, (provider, model, adapter) in enumerate(targets):
                is_primary = idx == 0
                attempts = max(1, retries + 1) if is_primary else 1

                if not self._circuit_breaker.allow_request(provider.value):
                    last_exc = LLMError(
                        provider=provider.value,
                        model=model,
                        message=f"Circuit breaker OPEN for provider '{provider.value}'",
                    )
                    if idx + 1 < len(targets):
                        next_provider, next_model, _ = targets[idx + 1]
                        metrics_registry.inc_counter(
                            "aaise_llm_failovers_total",
                            labels={"from_provider": provider.value, "to_provider": next_provider.value},
                        )
                        logger.warning(
                            "LLM circuit OPEN for provider=%s; failing over agent=%s to %s/%s",
                            provider.value,
                            resolved_config.agent_type,
                            next_provider.value,
                            next_model,
                        )
                    continue

                attempt_req = request.model_copy(
                    update={
                        "provider": provider,
                        "model": model,
                        "fallback_provider": None,
                        "fallback_model": None,
                        "max_retries": 0,
                        "workflow_run_id": effective_run_id,
                    }
                )

                target_failed_exc: LLMError | None = None
                for attempt in range(1, attempts + 1):
                    try:
                        await self._rate_limiter.acquire(provider.value)
                    except LLMRateLimitError as rl_exc:
                        last_exc = rl_exc
                        metrics_registry.inc_counter(
                            "aaise_llm_errors_total",
                            labels={"provider": provider.value, "error_type": type(rl_exc).__name__},
                        )
                        break

                    try:
                        resp = await adapter.complete(attempt_req)
                        self._circuit_breaker.record_success(provider.value)
                        span.set_attribute("provider", resp.provider.value)
                        span.set_attribute("model", resp.model)
                        span.set_attribute("latency_ms", resp.latency_ms)
                        span.set_attribute("prompt_tokens", resp.usage.prompt_tokens)
                        span.set_attribute("completion_tokens", resp.usage.completion_tokens)
                        span.set_attribute("total_tokens", resp.usage.total_tokens)
                        metrics_registry.inc_counter(
                            "aaise_llm_requests_total",
                            labels={"agent": agent_label, "provider": resp.provider.value, "status": "success"},
                        )
                        metrics_registry.observe_histogram(
                            "aaise_llm_latency_seconds",
                            resp.latency_ms / 1000.0,
                            labels={"provider": resp.provider.value},
                        )
                        metrics_registry.inc_counter(
                            "aaise_llm_tokens_total",
                            resp.usage.prompt_tokens,
                            labels={"agent": agent_label, "provider": resp.provider.value, "token_type": "prompt"},
                        )
                        metrics_registry.inc_counter(
                            "aaise_llm_tokens_total",
                            resp.usage.completion_tokens,
                            labels={"agent": agent_label, "provider": resp.provider.value, "token_type": "completion"},
                        )
                        return resp
                    except LLMError as exc:
                        last_exc = exc
                        target_failed_exc = exc
                        metrics_registry.inc_counter(
                            "aaise_llm_errors_total",
                            labels={"provider": provider.value, "error_type": type(exc).__name__},
                        )
                        if is_primary and attempt < attempts and self._is_retryable_error(exc):
                            backoff = min(base_backoff_seconds * (2 ** (attempt - 1)), 4.0)
                            logger.warning(
                                "LLM transient failure for agent=%s provider=%s model=%s attempt=%d/%d error=%s; "
                                "retrying in %.1fs",
                                resolved_config.agent_type,
                                provider.value,
                                model,
                                attempt,
                                attempts,
                                redact_sensitive_text(str(exc)),
                                backoff,
                            )
                            if backoff > 0:
                                await asyncio.sleep(backoff)
                            continue
                        break

                if target_failed_exc is not None:
                    self._circuit_breaker.record_failure(provider.value, target_failed_exc)

                if last_exc is not None and idx + 1 < len(targets):
                    next_provider, next_model, _ = targets[idx + 1]
                    metrics_registry.inc_counter(
                        "aaise_llm_failovers_total",
                        labels={"from_provider": provider.value, "to_provider": next_provider.value},
                    )
                    logger.warning(
                        "LLM failover triggered for agent=%s from=%s/%s to=%s/%s error=%s",
                        resolved_config.agent_type,
                        provider.value,
                        model,
                        next_provider.value,
                        next_model,
                        redact_sensitive_text(str(last_exc)),
                    )

            metrics_registry.inc_counter(
                "aaise_llm_requests_total",
                labels={"agent": agent_label, "provider": request.provider.value, "status": "error"},
            )
            if last_exc is not None:
                raise last_exc
            raise LLMError(provider=request.provider.value, model=request.model, message="No LLM targets available")

    async def execute_agent(
        self,
        session: Session | None,
        project_id: uuid.UUID | None,
        agent: AgentType | str,
        messages: list[LLMMessage],
        base_system_prompt: str | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        resolved = self.resolve_agent_config(session, project_id, agent)
        req = self.build_agent_request(
            resolved,
            messages=messages,
            base_system_prompt=base_system_prompt,
            **kwargs,
        )
        return await self.execute_request(resolved, req)
