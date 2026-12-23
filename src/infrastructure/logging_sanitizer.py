import logging
import os
import re
from typing import Any

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bbedrock-api-key-[A-Za-z0-9+/=_-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9\-_]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(?:bearer\s+)?eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)\b(?:postgresql|postgres|mysql|mssql|mongodb(?:\+srv)?|redis|amqp)://[^\s\"'<>:@]+:[^\s\"'<>@]+@[^\s\"'<>]+"),
)

_QUERY_TICKET_PATTERN = re.compile(r"(?i)([?&]ticket=)[^&\s\"']+")
_SANITIZED_LOGGER_NAMES = ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi")

_SENSITIVE_ENV_TOKENS = ("_API_KEY", "_SECRET", "_TOKEN", "_PASSWORD", "_PWD", "BEDROCK")


def _collect_runtime_secrets() -> list[str]:
    secrets: list[str] = []
    try:
        from src.infrastructure.config import settings

        secrets.extend(settings.iter_secret_values())
    except (ImportError, AttributeError):
        secrets = list(secrets)
    for env_k, env_v in os.environ.items():
        if env_v and len(env_v) > 4 and any(tok in env_k.upper() for tok in _SENSITIVE_ENV_TOKENS):
            secrets.append(env_v)
    return secrets


def redact_sensitive_text(text: Any) -> str:
    if text is None:
        return ""
    out = str(text)
    if not out:
        return out
    for secret in _collect_runtime_secrets():
        if secret and len(secret) > 4 and secret in out:
            out = out.replace(secret, "[REDACTED]")
    for rx in _SECRET_PATTERNS:
        out = rx.sub("[REDACTED]", out)
    out = _QUERY_TICKET_PATTERN.sub(r"\1[REDACTED]", out)
    return out


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive_text(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def _attach_filter_to_logger(target_logger: logging.Logger) -> None:
    if not any(isinstance(f, SecretRedactingFilter) for f in target_logger.filters):
        target_logger.addFilter(SecretRedactingFilter())
    for handler in target_logger.handlers:
        if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
            handler.addFilter(SecretRedactingFilter())


def install_global_log_sanitizer() -> None:
    for name in _SANITIZED_LOGGER_NAMES:
        _attach_filter_to_logger(logging.getLogger(name))
