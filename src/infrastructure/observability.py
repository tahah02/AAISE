"""Structured JSON logging, low-cardinality Prometheus metrics, OTel spans, and safe WorkflowEventORM writer."""

import collections
import contextlib
import contextvars
import datetime
import json
import logging
import threading
import time
import uuid
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from src.infrastructure.db.models import WorkflowEventORM
from src.infrastructure.logging_sanitizer import redact_sensitive_text

_workflow_run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "aaise_workflow_run_id", default=None
)

_FORBIDDEN_METRIC_LABELS = frozenset({"workflow_run_id", "project_id", "user_id", "session_id", "prompt"})
_STRIPPED_EVENT_KEYS = frozenset({
    "prompt",
    "prompts",
    "systemprompt",
    "messages",
    "apikey",
    "token",
    "accesstoken",
    "bearertoken",
    "secret",
    "password",
    "passwd",
    "credentials",
})
_LATENCY_BUCKETS: tuple[float, ...] = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0)


def get_workflow_run_id() -> str | None:
    return _workflow_run_id_var.get()


@contextlib.contextmanager
def workflow_run_context(workflow_run_id: str | uuid.UUID | None) -> Generator[None, None, None]:
    token = _workflow_run_id_var.set(str(workflow_run_id) if workflow_run_id else None)
    try:
        yield
    finally:
        _workflow_run_id_var.reset(token)


class StructuredJSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        msg = redact_sensitive_text(record.getMessage())
        payload: dict[str, Any] = {
            "timestamp": datetime.datetime.fromtimestamp(record.created, tz=datetime.UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "workflow_run_id": getattr(record, "workflow_run_id", None) or get_workflow_run_id(),
            "message": msg,
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


class _CorrelationLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "workflow_run_id", None):
            record.workflow_run_id = get_workflow_run_id()
        return True


def install_structured_json_logging(root_logger: logging.Logger | None = None) -> None:
    target = root_logger or logging.getLogger()
    if not any(isinstance(f, _CorrelationLogFilter) for f in target.filters):
        target.addFilter(_CorrelationLogFilter())
    for handler in target.handlers:
        if not isinstance(handler.formatter, StructuredJSONFormatter):
            handler.setFormatter(StructuredJSONFormatter())


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    pairs = [f'{k}="{_escape_prom_label(v)}"' for k, v in sorted(labels.items())]
    return "{" + ",".join(pairs) + "}"


class MetricsRegistry:
    """Thread-safe low-cardinality Prometheus exposition registry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._histograms: dict[str, dict[tuple[tuple[str, str], ...], dict[str, Any]]] = {}
        self._help: dict[str, tuple[str, str]] = {
            "aaise_llm_requests_total": ("counter", "Total LLM requests by agent, provider, and status."),
            "aaise_llm_errors_total": ("counter", "Total LLM errors by provider and error type."),
            "aaise_llm_failovers_total": ("counter", "Total LLM automatic failover events."),
            "aaise_llm_latency_seconds": ("histogram", "LLM request latency in seconds."),
            "aaise_llm_tokens_total": ("counter", "Total LLM tokens consumed by agent, provider, and token type."),
            "aaise_workflows_active": ("gauge", "Currently active AAISE workflow runs."),
            "aaise_workflows_total": ("counter", "Total workflow runs finished by terminal status."),
            "aaise_approval_wait_seconds": ("histogram", "Human approval gate wait duration in seconds."),
            "aaise_guardrail_blocks_total": ("counter", "Total guardrail block/quarantine events by category."),
            "aaise_sandbox_executions_total": ("counter", "Total sandbox executions by runtime, phase, and status."),
        }
        self._init_default_series()

    def _init_default_series(self) -> None:
        self._gauges.setdefault("aaise_workflows_active", {(): 0.0})
        for name, (mtype, _) in self._help.items():
            if mtype == "counter":
                self._counters.setdefault(name, {})
            elif mtype == "gauge":
                self._gauges.setdefault(name, {})
            elif mtype == "histogram":
                self._histograms.setdefault(name, {})

    @staticmethod
    def _validate_labels(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        cleaned: dict[str, str] = {}
        for k, v in labels.items():
            key = str(k).strip()
            if key in _FORBIDDEN_METRIC_LABELS:
                raise ValueError(f"High-cardinality metric label '{key}' is forbidden.")
            cleaned[key] = str(v).strip()[:64]
        return tuple(sorted(cleaned.items()))

    def inc_counter(self, name: str, amount: float = 1.0, labels: dict[str, str] | None = None) -> None:
        key = self._validate_labels(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0.0) + float(amount)

    def inc_gauge(self, name: str, delta: float = 1.0, labels: dict[str, str] | None = None) -> None:
        key = self._validate_labels(labels)
        with self._lock:
            series = self._gauges.setdefault(name, {})
            series[key] = max(0.0, series.get(key, 0.0) + float(delta))

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        key = self._validate_labels(labels)
        with self._lock:
            series = self._gauges.setdefault(name, {})
            series[key] = float(value)

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
        buckets: tuple[float, ...] = _LATENCY_BUCKETS,
    ) -> None:
        key = self._validate_labels(labels)
        val = max(0.0, float(value))
        with self._lock:
            series = self._histograms.setdefault(name, {})
            entry = series.get(key)
            if entry is None:
                entry = {"buckets": {b: 0 for b in buckets}, "count": 0, "sum": 0.0}
                series[key] = entry
            for b in entry["buckets"]:
                if val <= b:
                    entry["buckets"][b] += 1
            entry["count"] += 1
            entry["sum"] += val

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name, (mtype, help_text) in self._help.items():
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {mtype}")
                if mtype == "counter":
                    for label_tuple, val in sorted(self._counters.get(name, {}).items()):
                        lbl = _format_labels(dict(label_tuple))
                        lines.append(f"{name}{lbl} {val:g}")
                elif mtype == "gauge":
                    for label_tuple, val in sorted(self._gauges.get(name, {}).items()):
                        lbl = _format_labels(dict(label_tuple))
                        lines.append(f"{name}{lbl} {val:g}")
                elif mtype == "histogram":
                    for label_tuple, entry in sorted(self._histograms.get(name, {}).items()):
                        base_labels = dict(label_tuple)
                        for b, cnt in sorted(entry["buckets"].items()):
                            b_lbl = _format_labels({**base_labels, "le": f"{b:g}"})
                            lines.append(f"{name}_bucket{b_lbl} {cnt}")
                        inf_lbl = _format_labels({**base_labels, "le": "+Inf"})
                        lines.append(f"{name}_bucket{inf_lbl} {entry['count']}")
                        lbl = _format_labels(base_labels)
                        lines.append(f"{name}_sum{lbl} {entry['sum']:.6f}")
                        lines.append(f"{name}_count{lbl} {entry['count']}")
        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()


@dataclass
class SpanRecord:
    name: str
    workflow_run_id: str | None
    started_at: float
    duration_ms: int = 0
    status: str = "OK"
    attributes: dict[str, Any] = field(default_factory=dict)

    def set_attribute(self, key: str, value: Any) -> None:
        if isinstance(value, str):
            self.attributes[key] = redact_sensitive_text(value)
        else:
            self.attributes[key] = value


_recent_spans: collections.deque[SpanRecord] = collections.deque(maxlen=200)
_spans_lock = threading.Lock()


def get_recent_spans(limit: int = 50) -> list[SpanRecord]:
    with _spans_lock:
        return list(_recent_spans)[-limit:]


@contextlib.contextmanager
def trace_span(
    name: str,
    attributes: dict[str, Any] | None = None,
    workflow_run_id: str | None = None,
) -> Generator[SpanRecord, None, None]:
    """OTel-compatible tracing context manager with safe no-op fallback when opentelemetry is not installed."""
    run_id = workflow_run_id or get_workflow_run_id()
    record = SpanRecord(name=name, workflow_run_id=run_id, started_at=time.perf_counter())
    if attributes:
        for k, v in attributes.items():
            record.set_attribute(k, v)
    if run_id:
        record.set_attribute("workflow_run_id", run_id)

    otel_cm: Any = None
    try:
        from opentelemetry import trace as otel_trace

        tracer = otel_trace.get_tracer("aaise")
        otel_cm = tracer.start_as_current_span(name)
        otel_span = otel_cm.__enter__()
        for k, v in record.attributes.items():
            if isinstance(v, (str, int, float, bool)):
                otel_span.set_attribute(k, v)
    except ImportError:
        otel_cm = None

    try:
        yield record
    except Exception as exc:
        record.status = "ERROR"
        record.set_attribute("error_type", type(exc).__name__)
        if otel_cm is not None:
            otel_cm.__exit__(type(exc), exc, exc.__traceback__)
            otel_cm = None
        raise
    finally:
        record.duration_ms = int((time.perf_counter() - record.started_at) * 1000)
        if otel_cm is not None:
            otel_cm.__exit__(None, None, None)
        with _spans_lock:
            _recent_spans.append(record)


def _sanitize_event_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            normalized_key = "".join(ch for ch in key_str.lower() if ch.isalnum())
            if normalized_key in _STRIPPED_EVENT_KEYS:
                continue
            cleaned[key_str] = _sanitize_event_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_event_payload(item) for item in obj[:50]]
    if isinstance(obj, str):
        return redact_sensitive_text(obj)[:1000]
    return obj


def record_workflow_event(
    db: Session,
    workflow_run_id: uuid.UUID | str,
    event_type: str,
    phase: str | None = None,
    payload: dict[str, Any] | None = None,
    *,
    commit: bool = False,
) -> WorkflowEventORM:
    """Centralized, secret-safe WorkflowEventORM writer (flushes inside caller transaction)."""
    run_uuid = workflow_run_id if isinstance(workflow_run_id, uuid.UUID) else uuid.UUID(str(workflow_run_id))
    safe_body: dict[str, Any] = _sanitize_event_payload(payload or {})
    if phase:
        safe_body["phase"] = phase
    event = WorkflowEventORM(
        workflow_run_id=run_uuid,
        event_type=str(event_type)[:100],
        event_payload=json.dumps(safe_body, ensure_ascii=False),
    )
    db.add(event)
    db.flush()
    if commit:
        db.commit()
    return event
