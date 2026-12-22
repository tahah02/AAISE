import asyncio
import json
import logging
import os
import time
from typing import Any, Literal, cast

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["LITELLM_MODE"] = "DEV"
os.environ["LITELLM_TELEMETRY"] = "False"
import litellm

litellm.telemetry = False
litellm.suppress_debug_info = True
litellm.drop_params = True

from src.domain.enums import LLMProvider
from src.domain.exceptions import (
    LLMAuthError,
    LLMError,
    LLMModelNotFoundError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from src.infrastructure.config import settings
from src.ports.llm_gateway import (
    ILLMGateway,
    LLMRequest,
    LLMResponse,
    TokenUsage,
    ToolCall,
)

logger = logging.getLogger(__name__)


class LiteLLMAdapter(ILLMGateway):
    SUPPORTED_PROVIDERS: frozenset[LLMProvider] = frozenset({
        LLMProvider.GEMINI,
        LLMProvider.GROQ,
        LLMProvider.OPENROUTER,
        LLMProvider.ANTHROPIC,
        LLMProvider.BEDROCK,
        LLMProvider.OPENAI,
        LLMProvider.DEEPSEEK,
        LLMProvider.CUSTOM,
    })

    def _get_api_key(self, provider: LLMProvider, agent_key: str | None = None) -> str | None:
        key_var = f"{provider.value.upper()}_API_KEY"
        scoped_var = f"{agent_key.strip().upper()}_{key_var}" if agent_key else None
        file_vals: dict[str, str | None] = {}
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from dotenv import dotenv_values
                file_vals = dotenv_values(".env")
            except (ImportError, OSError):
                file_vals = {}
        if scoped_var:
            scoped_val = file_vals.get(scoped_var) or os.environ.get(scoped_var)
            if scoped_val:
                return scoped_val
        if provider == LLMProvider.BEDROCK:
            for k in ("AWS_BEARER_TOKEN_BEDROCK", "BEDROCK_API_KEY"):
                val = file_vals.get(k) or os.environ.get(k)
                if val:
                    return val
            return settings.get_secret("AWS_BEARER_TOKEN_BEDROCK")
        if file_vals.get(key_var):
            return file_vals[key_var]
        if provider == LLMProvider.CUSTOM:
            return settings.get_secret("CUSTOM_LLM_API_KEY") or "dummy-key"
        return settings.get_secret(key_var) or os.environ.get(key_var)

    def get_default_model(self, provider: LLMProvider) -> str:
        provider_cfg = settings.llm_config.providers.get(provider)
        if provider_cfg:
            return provider_cfg.default_model
        raise ValueError(f"No configuration found for provider '{provider.value}'")

    def _format_model_identifier(self, provider: LLMProvider, model: str) -> str:
        clean_model = model.strip()
        prefix = f"{provider.value}/"
        if clean_model.startswith(prefix):
            return clean_model
        if provider == LLMProvider.ANTHROPIC:
            return clean_model if clean_model.startswith("anthropic/") else f"anthropic/{clean_model}"
        if provider in (LLMProvider.OPENAI, LLMProvider.CUSTOM):
            return clean_model if clean_model.startswith("openai/") else f"openai/{clean_model}"
        return f"{prefix}{clean_model}"

    def _redact_secrets(self, text: str) -> str:
        from src.infrastructure.logging_sanitizer import redact_sensitive_text

        return redact_sensitive_text(text)

    async def list_models(self, provider: LLMProvider) -> list[str]:
        if provider not in self.SUPPORTED_PROVIDERS:
            raise ValueError(f"LiteLLMAdapter does not support provider '{provider.value}'")

        # Returns the list of pre-configured candidate models from versioned config
        provider_cfg = settings.llm_config.providers.get(provider)
        if provider_cfg and provider_cfg.available_models:
            return list(provider_cfg.available_models)
        return []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        if request.provider not in self.SUPPORTED_PROVIDERS:
            raise ValueError(
                f"LiteLLMAdapter cannot complete requests for provider '{request.provider.value}'"
            )

        api_key = self._get_api_key(request.provider, agent_key=request.agent_key)
        if not api_key:
            raise LLMAuthError(
                provider=request.provider.value,
                model=request.model,
                message=f"Missing API key for provider '{request.provider.value}'. Set in environment variables.",
            )

        model_name = request.model or self.get_default_model(request.provider)
        litellm_model = self._format_model_identifier(request.provider, model_name)

        messages_payload: list[dict[str, Any]] = []
        for msg in request.messages:
            m: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.role == "tool" and msg.tool_call_id:
                m["tool_call_id"] = msg.tool_call_id
            if msg.tool_calls:
                m["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments) if isinstance(tc.arguments, dict) else str(tc.arguments),
                        },
                    }
                    for tc in msg.tool_calls
                ]
            messages_payload.append(m)

        token_limits = settings.llm_config.token_limits
        configured_timeout = max(request.timeout_seconds, token_limits.request_timeout_seconds)
        kwargs: dict[str, Any] = {
            "model": litellm_model,
            "messages": messages_payload,
            "temperature": request.temperature,
            "timeout": configured_timeout,
        }
        if request.provider == LLMProvider.BEDROCK:
            os.environ["AWS_BEARER_TOKEN_BEDROCK"] = api_key
            region = os.environ.get("AWS_REGION_NAME") or settings.AWS_REGION_NAME
            try:
                from dotenv import dotenv_values
                region = dotenv_values(".env").get("AWS_REGION_NAME") or region
            except (ImportError, OSError):
                region = region or "us-east-1"
            kwargs["aws_region_name"] = region
        else:
            kwargs["api_key"] = api_key

        if settings.CUSTOM_LLM_API_BASE:
            kwargs["api_base"] = settings.CUSTOM_LLM_API_BASE

        if request.max_tokens is not None:
            if "gemini-3" in litellm_model.lower():
                # Gemini 3+ thinking tokens count toward max_tokens; enforce configured floor and reasoning effort
                kwargs["max_tokens"] = max(request.max_tokens, token_limits.gemini3_min_output_tokens)
                kwargs["reasoning_effort"] = token_limits.gemini3_reasoning_effort
            else:
                kwargs["max_tokens"] = request.max_tokens
        elif "gemini-3" in litellm_model.lower():
            kwargs["reasoning_effort"] = token_limits.gemini3_reasoning_effort

        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters.model_dump(),
                    },
                }
                for tool in request.tools
            ]

        if request.response_schema is not None:
            kwargs["response_format"] = {"type": "json_object"}

        start_time = time.perf_counter()
        attempts = 0
        max_attempts = max(1, request.max_retries + 1)
        transient_max_attempts = 6
        last_exception: Exception | None = None

        while attempts < transient_max_attempts:
            attempts += 1
            try:
                response = await litellm.acompletion(**kwargs)
                latency_ms = int((time.perf_counter() - start_time) * 1000)

                choice = response.choices[0]
                message = choice.message
                content = getattr(message, "content", None) or ""
                finish_reason_raw = getattr(choice, "finish_reason", "stop") or "stop"

                # Parse tool calls
                parsed_tool_calls: list[ToolCall] | None = None
                raw_tool_calls = getattr(message, "tool_calls", None)
                if raw_tool_calls:
                    parsed_tool_calls = []
                    for rtc in raw_tool_calls:
                        call_id = getattr(rtc, "id", "")
                        fn = getattr(rtc, "function", None)
                        fn_name = getattr(fn, "name", "") if fn else ""
                        fn_args_raw = getattr(fn, "arguments", "{}") if fn else "{}"
                        try:
                            fn_args = json.loads(fn_args_raw) if isinstance(fn_args_raw, str) else dict(fn_args_raw)
                        except (json.JSONDecodeError, TypeError, ValueError):
                            fn_args = {"raw": fn_args_raw}
                        parsed_tool_calls.append(ToolCall(id=call_id, name=fn_name, arguments=fn_args))

                finish_reason_map = {
                    "stop": "stop",
                    "tool_calls": "tool_calls",
                    "function_call": "tool_calls",
                    "length": "length",
                }
                finish_reason = finish_reason_map.get(finish_reason_raw, "stop")
                if parsed_tool_calls and finish_reason == "stop":
                    finish_reason = "tool_calls"

                # Usage extraction
                usage_obj = getattr(response, "usage", None)
                prompt_tokens = getattr(usage_obj, "prompt_tokens", 0) or 0
                completion_tokens = getattr(usage_obj, "completion_tokens", 0) or 0
                total_tokens = getattr(usage_obj, "total_tokens", prompt_tokens + completion_tokens) or 0

                return LLMResponse(
                    provider=request.provider,
                    model=model_name,
                    content=content,
                    tool_calls=parsed_tool_calls,
                    usage=TokenUsage(
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        estimated_cost_usd=0.0,
                    ),
                    latency_ms=latency_ms,
                    finish_reason=cast(
                        Literal["stop", "tool_calls", "length", "error"],
                        finish_reason if finish_reason in ("stop", "tool_calls", "length", "error") else "stop",
                    ),
                )

            except litellm.AuthenticationError as exc:  # type: ignore[attr-defined]
                clean_msg = self._redact_secrets(str(exc))
                raise LLMAuthError(
                    provider=request.provider.value,
                    model=model_name,
                    message=f"Authentication failed: {clean_msg}",
                ) from exc

            except litellm.NotFoundError as exc:  # type: ignore[attr-defined]
                clean_msg = self._redact_secrets(str(exc))
                last_exception = LLMModelNotFoundError(
                    provider=request.provider.value,
                    model=model_name,
                    message=f"Model not found or unavailable: {clean_msg}",
                )
                break

            except litellm.RateLimitError as exc:  # type: ignore[attr-defined]
                clean_msg = self._redact_secrets(str(exc))
                last_exception = LLMRateLimitError(
                    provider=request.provider.value,
                    model=model_name,
                    message=f"Rate limit exceeded (attempt {attempts}/{max_attempts}): {clean_msg}",
                )
                # If prompt exceeds model's TPM quota, immediate failover to fallback without retrying
                if "too large" in clean_msg.lower() or "limit" in clean_msg.lower() and "requested" in clean_msg.lower():
                    break
                if attempts < max_attempts:
                    await asyncio.sleep(1.0 * attempts)
                    continue
                break

            except litellm.Timeout as exc:  # type: ignore[attr-defined]
                clean_msg = self._redact_secrets(str(exc))
                timeout_attempts = min(max_attempts, 2)
                last_exception = LLMTimeoutError(
                    provider=request.provider.value,
                    model=model_name,
                    message=f"Request timed out (attempt {attempts}/{timeout_attempts}): {clean_msg}",
                )
                if attempts < timeout_attempts:
                    await asyncio.sleep(0.5 * attempts)
                    continue
                break

            except Exception as exc:  # noqa: BLE001 - wrap all LiteLLM/provider transport failures
                clean_msg = self._redact_secrets(str(exc))
                last_exception = LLMError(
                    provider=request.provider.value,
                    model=model_name,
                    message=f"Provider error: {clean_msg}",
                )
                # Specific Smart Wait & Retry for Google 503 / High Demand spikes
                is_503_high_demand = any(
                    k in clean_msg.lower()
                    for k in ("503", "high demand", "spikes in demand", "temporarily unavailable", "serviceunavailable")
                )
                if is_503_high_demand and attempts < transient_max_attempts:
                    backoff = min(15.0 + (5.0 * (attempts - 1)), 35.0)
                    logger.warning(
                        f"Google 503 High Demand on {model_name} (attempt {attempts}/{transient_max_attempts}). "
                        f"Waiting {backoff:.0f}s for cluster demand spike to clear before automatic smart retry..."
                    )
                    await asyncio.sleep(backoff)
                    continue

                # Standard retry for transient socket/connection errors
                transient_signals = (
                    "connection", "overloaded", "unavailable", "timeout",
                    "getaddrinfo", "socket", "dns", "ssl"
                )
                if attempts < transient_max_attempts and any(k in clean_msg.lower() for k in transient_signals):
                    backoff = 3.0 + (3.0 * attempts)
                    logger.warning(
                        f"Transient connection error on {model_name} (attempt {attempts}/{transient_max_attempts}). "
                        f"Backing off {backoff:.1f}s before retry."
                    )
                    await asyncio.sleep(backoff)
                    continue
                break

        if last_exception:
            fb_model = getattr(request, "fallback_model", None)
            fb_provider_raw = getattr(request, "fallback_provider", None)
            if fb_provider_raw is not None and not isinstance(fb_provider_raw, LLMProvider):
                try:
                    fb_provider = LLMProvider(str(fb_provider_raw).lower())
                except ValueError:
                    fb_provider = request.provider
            else:
                fb_provider = fb_provider_raw or request.provider

            if fb_model and (fb_model != model_name or fb_provider != request.provider):
                fallback_req = LLMRequest(
                    provider=fb_provider,
                    model=fb_model,
                    agent_key=request.agent_key,
                    messages=request.messages,
                    tools=request.tools,
                    response_schema=request.response_schema,
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                    timeout_seconds=request.timeout_seconds,
                    max_retries=request.max_retries,
                    fallback_model=None,
                    fallback_provider=None,
                )
                logger.warning(
                    f"Primary model {request.provider.value}/{model_name} failed ({last_exception}). "
                    f"Failing over to fallback {fb_provider.value}/{fb_model}..."
                )
                return await self.complete(fallback_req)
            raise last_exception
        raise LLMError(provider=request.provider.value, model=model_name, message="Unexpected retry loop termination")
