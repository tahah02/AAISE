from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from src.domain.enums import LLMProvider
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage


class CassetteExhaustedError(RuntimeError):
    pass


class CassetteLLMGateway(ILLMGateway):
    def __init__(
        self,
        cassette_path: Path | str,
        *,
        strict_order: bool = False,
        response_overrides: dict[str, list[str]] | None = None,
        repeat_last_on_exhaust: bool = False,
    ) -> None:
        self.cassette_path = Path(cassette_path)
        raw = json.loads(self.cassette_path.read_text(encoding="utf-8"))
        self.metadata: dict[str, Any] = {
            k: v for k, v in raw.items() if k != "calls"
        }
        self._strict_order = strict_order
        self._repeat_last_on_exhaust = repeat_last_on_exhaust
        self._ordered_queue: deque[dict[str, Any]] = deque()
        self._by_agent: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
        self._last_by_agent: dict[str, dict[str, Any]] = {}
        self._overrides: dict[str, deque[str]] = {
            k: deque(v) for k, v in (response_overrides or {}).items()
        }
        self.played_calls: list[dict[str, Any]] = []

        for entry in raw.get("calls", []):
            if "response" not in entry:
                continue
            self._ordered_queue.append(entry)
            agent_key = str(entry.get("agent_key") or "UNKNOWN")
            self._by_agent[agent_key].append(entry)

    def _pop_entry(self, agent_key: str) -> dict[str, Any]:
        if self._strict_order:
            if not self._ordered_queue:
                raise CassetteExhaustedError(
                    f"Cassette '{self.cassette_path.name}' exhausted at call "
                    f"#{len(self.played_calls) + 1} (agent={agent_key})."
                )
            entry = self._ordered_queue.popleft()
            recorded_agent = str(entry.get("agent_key") or "UNKNOWN")
            if agent_key and recorded_agent != agent_key:
                raise CassetteExhaustedError(
                    f"Cassette strict-order mismatch at call #{len(self.played_calls) + 1}: "
                    f"expected agent={recorded_agent}, got agent={agent_key}."
                )
            self._last_by_agent[recorded_agent] = entry
            return entry

        queue = self._by_agent.get(agent_key)
        if queue:
            entry = queue.popleft()
            self._last_by_agent[agent_key] = entry
            return entry
        if self._repeat_last_on_exhaust and agent_key in self._last_by_agent:
            return self._last_by_agent[agent_key]
        raise CassetteExhaustedError(
            f"Cassette '{self.cassette_path.name}' has no remaining recorded responses "
            f"for agent_key='{agent_key}'."
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        agent_key = str(request.agent_key or "UNKNOWN")
        if agent_key in self._overrides and self._overrides[agent_key]:
            override_content = self._overrides[agent_key].popleft()
            self.played_calls.append({
                "call_index": len(self.played_calls) + 1,
                "agent_key": agent_key,
                "source": "override",
            })
            return LLMResponse(
                provider=request.provider,
                model=request.model,
                content=override_content,
                usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
                latency_ms=10,
                finish_reason="stop",
            )

        entry = self._pop_entry(agent_key)
        resp_data = entry["response"]
        usage_raw = resp_data.get("usage") or {}
        usage = TokenUsage(
            prompt_tokens=int(usage_raw.get("prompt_tokens", 0)),
            completion_tokens=int(usage_raw.get("completion_tokens", 0)),
            total_tokens=int(usage_raw.get("total_tokens", 0)),
            estimated_cost_usd=float(usage_raw.get("estimated_cost_usd", 0.0)),
        )
        self.played_calls.append({
            "call_index": len(self.played_calls) + 1,
            "recorded_call_index": entry.get("call_index"),
            "agent_key": agent_key,
            "source": "cassette",
        })
        return LLMResponse(
            provider=request.provider,
            model=str(resp_data.get("model") or request.model),
            content=str(resp_data.get("content") or ""),
            usage=usage,
            latency_ms=int(resp_data.get("latency_ms", 10)),
            finish_reason=resp_data.get("finish_reason", "stop"),
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        model = str(self.metadata.get("model") or "gemini-3.5-flash-lite")
        return [model]
