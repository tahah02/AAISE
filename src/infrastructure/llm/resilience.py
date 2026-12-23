import asyncio
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from src.domain.exceptions import (
    LLMRateLimitError,
    LLMTimeoutError,
    ValidationError,
)
from src.infrastructure.config import settings
from src.infrastructure.observability import metrics_registry

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_MARKERS = (
    "429",
    "500",
    "502",
    "503",
    "504",
    "timeout",
    "timed out",
    "overloaded",
    "unavailable",
    "connection",
    "rate limit",
    "throttl",
    "service unavailable",
)

_PERMANENT_ERROR_MARKERS = (
    "400",
    "401",
    "403",
    "404",
    "422",
    "invalid api key",
    "incorrect api key",
    "authentication",
    "unauthorized",
    "permission denied",
    "forbidden",
    "malformed",
    "invalid_request_error",
    "bad request",
    "not found",
)


def is_retryable_provider_error(exc: Exception) -> bool:
    if isinstance(exc, ValidationError):
        return False
    if isinstance(exc, (LLMRateLimitError, LLMTimeoutError, asyncio.TimeoutError, TimeoutError)):
        return True
    msg = str(exc).lower()
    if any(m in msg for m in _PERMANENT_ERROR_MARKERS):
        return False
    return any(m in msg for m in _RETRYABLE_STATUS_MARKERS)


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass
class _BucketState:
    tokens: float
    last_refill: float


class TokenBucketRateLimiter:
    def __init__(
        self,
        *,
        default_rpm: int | None = None,
        max_wait_seconds: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._default_rpm = default_rpm
        self._max_wait_seconds = max_wait_seconds
        self._clock: Callable[[], float] = clock or time.monotonic
        self._buckets: dict[str, _BucketState] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._guard = threading.Lock()

    def _get_rpm(self, provider: str) -> int:
        if self._default_rpm is not None:
            return max(0, int(self._default_rpm))
        env_key = f"AAISE_LLM_RATE_LIMIT_RPM_{provider.strip().upper()}"
        override = os.getenv(env_key)
        if override is not None:
            try:
                return max(0, int(override))
            except ValueError:
                pass
        return max(0, int(settings.AAISE_LLM_RATE_LIMIT_RPM))

    def _get_max_wait(self) -> float:
        if self._max_wait_seconds is not None:
            return max(0.0, float(self._max_wait_seconds))
        return max(0.0, float(settings.AAISE_LLM_RATE_LIMIT_MAX_WAIT_SECONDS))

    def _get_lock(self, key: str) -> asyncio.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    async def acquire(self, provider: str) -> float:
        key = provider.strip().lower()
        rpm = self._get_rpm(key)
        if rpm <= 0:
            return 0.0

        capacity = float(rpm)
        refill_per_sec = capacity / 60.0
        max_wait = self._get_max_wait()
        lock = self._get_lock(key)

        async with lock:
            now = self._clock()
            state = self._buckets.get(key)
            if state is None:
                state = _BucketState(tokens=capacity, last_refill=now)
                self._buckets[key] = state
            else:
                elapsed = max(0.0, now - state.last_refill)
                state.tokens = min(capacity, state.tokens + elapsed * refill_per_sec)
                state.last_refill = now

            if state.tokens >= 1.0:
                state.tokens -= 1.0
                return 0.0

            wait_seconds = (1.0 - state.tokens) / refill_per_sec
            if wait_seconds > max_wait:
                metrics_registry.inc_counter(
                    "aaise_llm_rate_limit_waits_total",
                    labels={"provider": key, "outcome": "rejected"},
                )
                raise LLMRateLimitError(
                    key,
                    "*",
                    f"Rate limit exceeded for provider '{key}' ({rpm} RPM; required wait {wait_seconds:.2f}s > {max_wait:.2f}s).",
                )

            metrics_registry.inc_counter(
                "aaise_llm_rate_limit_waits_total",
                labels={"provider": key, "outcome": "waited"},
            )
            await asyncio.sleep(wait_seconds)
            now_after = self._clock()
            elapsed_after = max(0.0, now_after - state.last_refill)
            state.tokens = max(0.0, min(capacity, state.tokens + elapsed_after * refill_per_sec) - 1.0)
            state.last_refill = now_after
            return wait_seconds

    def reset(self) -> None:
        with self._guard:
            self._buckets.clear()
            self._locks.clear()


@dataclass
class _CircuitEntry:
    state: CircuitState = CircuitState.CLOSED
    failure_timestamps: deque[float] = field(default_factory=deque)
    opened_at: float = 0.0
    half_open_probe_in_flight: bool = False


class ProviderCircuitBreaker:
    def __init__(
        self,
        *,
        failure_threshold: int | None = None,
        window_seconds: float | None = None,
        recovery_seconds: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._window_seconds = window_seconds
        self._recovery_seconds = recovery_seconds
        self._clock: Callable[[], float] = clock or time.monotonic
        self._entries: dict[str, _CircuitEntry] = {}
        self._lock = threading.Lock()

    def _threshold(self) -> int:
        val = self._failure_threshold if self._failure_threshold is not None else settings.AAISE_LLM_CB_FAILURE_THRESHOLD
        return max(1, int(val))

    def _window(self) -> float:
        val = self._window_seconds if self._window_seconds is not None else settings.AAISE_LLM_CB_WINDOW_SECONDS
        return max(1.0, float(val))

    def _recovery(self) -> float:
        val = self._recovery_seconds if self._recovery_seconds is not None else settings.AAISE_LLM_CB_RECOVERY_SECONDS
        return max(1.0, float(val))

    def get_state(self, provider: str) -> CircuitState:
        key = provider.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return CircuitState.CLOSED
            if entry.state == CircuitState.OPEN and (self._clock() - entry.opened_at) >= self._recovery():
                return CircuitState.HALF_OPEN
            return entry.state

    def allow_request(self, provider: str) -> bool:
        key = provider.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return True

            if entry.state == CircuitState.CLOSED:
                return True

            now = self._clock()
            if entry.state == CircuitState.OPEN:
                if (now - entry.opened_at) >= self._recovery():
                    entry.state = CircuitState.HALF_OPEN
                    entry.half_open_probe_in_flight = True
                    logger.info("Circuit breaker HALF_OPEN probe started for provider=%s", key)
                    return True
                return False

            if entry.half_open_probe_in_flight:
                return False
            entry.half_open_probe_in_flight = True
            return True

    def record_success(self, provider: str) -> None:
        key = provider.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            if entry.state != CircuitState.CLOSED:
                logger.info("Circuit breaker CLOSED (recovered) for provider=%s", key)
            entry.state = CircuitState.CLOSED
            entry.failure_timestamps.clear()
            entry.opened_at = 0.0
            entry.half_open_probe_in_flight = False

    def record_failure(self, provider: str, exc: Exception) -> CircuitState:
        key = provider.strip().lower()
        if not is_retryable_provider_error(exc):
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None and entry.state == CircuitState.HALF_OPEN:
                    entry.half_open_probe_in_flight = False
                return entry.state if entry is not None else CircuitState.CLOSED

        now = self._clock()
        window = self._window()
        threshold = self._threshold()

        with self._lock:
            entry = self._entries.setdefault(key, _CircuitEntry())
            if entry.state == CircuitState.HALF_OPEN:
                entry.state = CircuitState.OPEN
                entry.opened_at = now
                entry.half_open_probe_in_flight = False
                entry.failure_timestamps.clear()
                metrics_registry.inc_counter(
                    "aaise_llm_circuit_breaker_trips_total",
                    labels={"provider": key, "reason": "half_open_probe_failed"},
                )
                logger.warning("Circuit breaker re-OPENED after failed HALF_OPEN probe for provider=%s", key)
                return entry.state

            cutoff = now - window
            while entry.failure_timestamps and entry.failure_timestamps[0] < cutoff:
                entry.failure_timestamps.popleft()
            entry.failure_timestamps.append(now)

            if len(entry.failure_timestamps) >= threshold and entry.state != CircuitState.OPEN:
                entry.state = CircuitState.OPEN
                entry.opened_at = now
                entry.half_open_probe_in_flight = False
                metrics_registry.inc_counter(
                    "aaise_llm_circuit_breaker_trips_total",
                    labels={"provider": key, "reason": "threshold_exceeded"},
                )
                logger.warning(
                    "Circuit breaker OPENED for provider=%s (%d failures in %.0fs; recovery in %.0fs)",
                    key,
                    len(entry.failure_timestamps),
                    window,
                    self._recovery(),
                )
            return entry.state

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()


default_rate_limiter = TokenBucketRateLimiter()
default_circuit_breaker = ProviderCircuitBreaker()
