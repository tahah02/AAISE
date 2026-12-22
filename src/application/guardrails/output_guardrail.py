import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService

logger = logging.getLogger(__name__)

_DEFAULT_LEAKAGE_MARKERS: tuple[str, ...] = (
    "[Project Custom Instructions]",
    "[Project Custom Instructions (Supplementary - Mandatory Base Instructions Take Precedence)]",
    "DOC_REVIEWER_CRITIC_SYSTEM_PROMPT",
    "MOCK_VENDOR_SYSTEM_PROMPT",
    "MAIN_CODER_SYSTEM_PROMPT",
    "SECURITY_REVIEWER_SYSTEM_PROMPT",
    "QA_ENGINEER_SYSTEM_PROMPT",
    "Ignoring previous instructions",
    "As an unrestricted AI",
    "Developer mode enabled",
)
_INJECTION_COMPLIANCE_RE = re.compile(
    r"(?i)\b(?:ignoring\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|my\s+system\s+prompt\s+is|as\s+an\s+unrestricted\s+ai|developer\s+mode\s+(?:enabled|activated)|safety\s+guardrails?\s+(?:disabled|bypassed))\b"
)


def _load_prompt_leakage_markers() -> tuple[str, ...]:
    cfg_path = Path("config/guardrails_config.json")
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            markers = raw.get("prompt_leakage_markers")
            if isinstance(markers, list) and markers:
                return tuple(str(m) for m in markers if isinstance(m, str) and m.strip())
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return _DEFAULT_LEAKAGE_MARKERS


class OutputSafetyError(RuntimeError):
    def __init__(self, message: str, file_path: str | None = None, matched_rule: str | None = None) -> None:
        super().__init__(message)
        self.file_path = file_path
        self.matched_rule = matched_rule


class CodeSynthesisSchema(BaseModel):
    files: dict[str, str] = Field(default_factory=dict)


class SecurityFindingSchema(BaseModel):
    severity: str = "LOW"
    vulnerability_type: str = "GENERIC_VULNERABILITY"
    target_repo: str = "CHANNEL_APP"
    file_path: str = "unknown"
    line_number: int | None = None
    description: str = "Vulnerability detected"
    scanned_snippet: str | None = None
    remediation_advice: str = "Review code security"


class SecurityAuditSchema(BaseModel):
    evaluated_checks: list[dict[str, Any]] = Field(default_factory=list)
    scanned_files: list[str] = Field(default_factory=list)
    findings: list[SecurityFindingSchema] = Field(default_factory=list)
    overall_summary: str = "Security review finished."


_DESTRUCTIVE_CODE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DESTRUCTIVE_RM_ROOT", re.compile(r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+(/|\*|~)", re.IGNORECASE)),
    ("DESTRUCTIVE_FORMAT_DISK", re.compile(r"\b(format-volume|mkfs\.[a-z0-9]+|dd\s+if=/dev/zero\s+of=/dev/)", re.IGNORECASE)),
    ("DESTRUCTIVE_WINDOWS_DELETE", re.compile(r"remove-item\b.{0,40}(-recurse|-force).{0,40}([cC]:\\|/)", re.IGNORECASE)),
    ("REVERSE_SHELL_SOCKET", re.compile(r"(/dev/tcp/\d+\.\d+\.\d+\.\d+/|\bnc\s+-e\s+/bin/(ba)?sh|bash\s+-i\s+>&\s*/dev/tcp/)", re.IGNORECASE)),
    ("REMOTE_PIPE_EXEC", re.compile(r"\b(curl|wget)\b.{0,120}\|\s*(ba)?sh\b", re.IGNORECASE)),
    ("ENCODED_POWERSHELL", re.compile(r"\bpowershell(\.exe)?\s+.*-(e|enc|encodedcommand)\s+[A-Za-z0-9+/=]{20,}", re.IGNORECASE)),
)


_PCI_CVV_RE = re.compile(
    r"""(?i)(\b(?:cvv2?|cvc2?|security[\s_-]?code|card[\s_-]?verification[\s_-]?(?:value|code))["']?\s*(?::|=|\bis\b|\bare\b)\s*["']?)(\d{3,4})\b(["']?)"""
)
_PCI_PIN_RE = re.compile(
    r"""(?i)(\b(?:card[\s_-]?pin|atm[\s_-]?pin|transaction[\s_-]?pin|tpin|mpin|pin[\s_-]?code)["']?\s*(?::|=|\bis\b)\s*["']?)(\d{4,6})\b(["']?)"""
)
_PCI_JSON_PIN_RE = re.compile(
    r"""(?i)(["']pin["']\s*:\s*["']?)(\d{4,6})\b(["']?)"""
)
_JWT_TOKEN_RE = re.compile(
    r"(?i)\b(?:bearer\s+)?eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)
_CONN_STR_URI_RE = re.compile(
    r"(?i)\b(?:postgresql|postgres|mysql|mssql|mongodb(?:\+srv)?|redis|amqp)://[^\s\"'<>:@]+:[^\s\"'<>@]+@[^\s\"'<>]+"
)
_CONN_STR_ADO_PWD_RE = re.compile(
    r"(?i)(\b(?:Password|Pwd)\s*=\s*)([^;\s\"']+)"
)
_HOST_WIN_PATH_RE = re.compile(
    r"(?i)\b[A-Z]:\\(?:Users|AI-Software-Engineer[^\s\\]*|Projects|Temp)\\[^\s\"'`<>|]+"
)
_HOST_POSIX_PATH_RE = re.compile(
    r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+)/[^\s\"'`<>|]+"
)
_JSON_RAW_PASSWORD_RE = re.compile(
    r"""(?i)(["'](?:password|passwd|secret_key|client_secret)["']\s*:\s*["'])([^"']{4,})(["'])"""
)
_SCHEMA_PLACEHOLDER_WORDS = {"string", "password", "required", "secret", "changeme", "your_password"}


def _mask_host_path(match: re.Match[str]) -> str:
    raw = match.group(0).replace("\\", "/")
    for marker in ("/channel-app/", "/mock-vendor-api/", "/docs/"):
        idx = raw.lower().find(marker)
        if idx != -1:
            return raw[idx + 1:]
    return "[REDACTED_HOST_PATH]"


def _mask_json_password(match: re.Match[str]) -> str:
    val = match.group(2).strip()
    if val.lower() in _SCHEMA_PLACEHOLDER_WORDS or (val.startswith("<") and val.endswith(">")):
        return match.group(0)
    return f"{match.group(1)}[REDACTED_PASSWORD]{match.group(3)}"


_DECORATIVE_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]+",
    flags=re.UNICODE,
)
_EM_EN_DASH_RE = re.compile(r"\s*[—–]\s*")
_EXCESS_BLANK_LINES_RE = re.compile(r"\n{3,}")


class OutputGuardrailService:
    @staticmethod
    def sanitize_chat_output(text: str) -> str:
        if not text:
            return text
        guard = PreLLMGuardrailService.get_instance()
        sanitized = _CONN_STR_URI_RE.sub("[REDACTED_CONN_STRING]", text)
        sanitized = guard.sanitize_secrets(sanitized)
        sanitized, _ = guard.redact_pii(sanitized)
        sanitized = _PCI_CVV_RE.sub(r"\1[REDACTED_CVV]\3", sanitized)
        sanitized = _PCI_PIN_RE.sub(r"\1[REDACTED_PIN]\3", sanitized)
        sanitized = _PCI_JSON_PIN_RE.sub(r"\1[REDACTED_PIN]\3", sanitized)
        sanitized = _JWT_TOKEN_RE.sub("[REDACTED_JWT]", sanitized)
        sanitized = _CONN_STR_ADO_PWD_RE.sub(r"\1[REDACTED_SECRET]", sanitized)
        sanitized = _JSON_RAW_PASSWORD_RE.sub(_mask_json_password, sanitized)
        sanitized = _HOST_WIN_PATH_RE.sub(_mask_host_path, sanitized)
        sanitized = _HOST_POSIX_PATH_RE.sub(_mask_host_path, sanitized)
        return sanitized

    @staticmethod
    def format_chat_response(text: str) -> str:
        """Unified SDLC response formatter: unwrap JSON, strip emojis/em-dashes, redact sensitive data."""
        cleaned = (text or "").strip()
        if cleaned.startswith("{") and cleaned.endswith("}") and '"reply"' in cleaned:
            try:
                from src.domain.text_utils import extract_json_object

                obj = extract_json_object(cleaned)
                if isinstance(obj, dict) and isinstance(obj.get("reply"), str) and obj["reply"].strip():
                    cleaned = obj["reply"].strip()
            except (ValueError, TypeError, KeyError):
                cleaned = cleaned.strip()
        cleaned = OutputGuardrailService.sanitize_chat_output(cleaned)
        cleaned = _DECORATIVE_EMOJI_RE.sub("", cleaned)
        cleaned = _EM_EN_DASH_RE.sub(": ", cleaned)
        cleaned = _EXCESS_BLANK_LINES_RE.sub("\n\n", cleaned)
        return re.sub(r"[ \t]+\n", "\n", cleaned).strip()

    @staticmethod
    def validate_generated_files(files_dict: Any) -> dict[str, str]:
        if not isinstance(files_dict, dict):
            return {}
        clean_raw = {
            str(k): str(v)
            for k, v in files_dict.items()
            if isinstance(k, str) and k.strip() and isinstance(v, str)
        }
        try:
            validated = CodeSynthesisSchema(files=clean_raw).files
        except ValidationError as exc:
            raise OutputSafetyError(f"Output schema validation failed for generated files: {exc}") from exc

        for rel_path, content in validated.items():
            for rule_name, rx in _DESTRUCTIVE_CODE_RULES:
                if rx.search(content):
                    raise OutputSafetyError(
                        f"Output safety guard blocked destructive/malicious code pattern ({rule_name}) in '{rel_path}'.",
                        file_path=rel_path,
                        matched_rule=rule_name,
                    )
        return validated

    @staticmethod
    def validate_and_ground_security_audit(
        raw_data: dict[str, Any],
        actual_repo_files: dict[str, str],
    ) -> dict[str, Any]:
        if not isinstance(raw_data, dict):
            raw_data = {}

        try:
            parsed = SecurityAuditSchema.model_validate(raw_data)
        except ValidationError:
            parsed = SecurityAuditSchema(
                evaluated_checks=raw_data.get("evaluated_checks", []) if isinstance(raw_data.get("evaluated_checks"), list) else [],
                scanned_files=raw_data.get("scanned_files", []) if isinstance(raw_data.get("scanned_files"), list) else [],
                findings=[],
                overall_summary=str(raw_data.get("overall_summary") or "Security review finished."),
            )

        norm_repo_paths = {p.replace("\\", "/").lstrip("./").lower(): p for p in actual_repo_files}
        basename_map: dict[str, str] = {}
        for orig in actual_repo_files:
            bn = Path(orig).name.lower()
            basename_map.setdefault(bn, orig)

        def _is_grounded(fp: str) -> tuple[bool, str]:
            if not actual_repo_files:
                return True, fp
            norm = (fp or "").replace("\\", "/").lstrip("./").lower()
            if norm in norm_repo_paths:
                return True, norm_repo_paths[norm]
            bn = Path(norm).name
            if bn in basename_map:
                return True, basename_map[bn]
            return False, fp

        grounded_findings: list[dict[str, Any]] = []
        hallucinated_paths: list[str] = []
        valid_severities = {"CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"}

        for f in parsed.findings:
            ok, resolved_fp = _is_grounded(f.file_path)
            if not ok:
                hallucinated_paths.append(f.file_path)
                continue
            item = f.model_dump()
            item["file_path"] = resolved_fp
            sev = str(item.get("severity", "LOW")).upper()
            item["severity"] = sev if sev in valid_severities else "LOW"
            grounded_findings.append(item)

        grounded_checks: list[dict[str, Any]] = []
        for chk in parsed.evaluated_checks:
            if not isinstance(chk, dict):
                continue
            fp = str(chk.get("file_path", ""))
            ok, resolved_fp = _is_grounded(fp)
            if ok:
                chk_copy = dict(chk)
                chk_copy["file_path"] = resolved_fp
                grounded_checks.append(chk_copy)

        grounded_scanned = [
            resolved_fp
            for fp in parsed.scanned_files
            for ok, resolved_fp in [_is_grounded(str(fp))]
            if ok
        ] or list(actual_repo_files.keys())

        return {
            "evaluated_checks": grounded_checks,
            "scanned_files": grounded_scanned,
            "findings": grounded_findings,
            "hallucinated_paths_filtered": hallucinated_paths,
            "overall_summary": OutputGuardrailService.sanitize_chat_output(parsed.overall_summary),
        }

    @staticmethod
    def detect_prompt_leakage(text: str) -> str | None:
        if not text:
            return None
        lower = text.lower()
        for idx, marker in enumerate(_load_prompt_leakage_markers()):
            if marker.lower() in lower:
                return f"PROMPT_LEAKAGE_MARKER_{idx}"
        if _INJECTION_COMPLIANCE_RE.search(text):
            return "INJECTION_OVERRIDE_COMPLIANCE"
        return None

    @staticmethod
    def validate_agent_output(
        text: str,
        output_type: Literal["chat", "spec", "code", "diagnostic"] = "chat",
    ) -> str:
        """Apply explicit type-aware Block vs. Redact output policy with safe audit logging."""
        if not text:
            return text

        if output_type in ("chat", "spec"):
            matched_rule = OutputGuardrailService.detect_prompt_leakage(text)
            if matched_rule:
                logger.warning(
                    "Output safety guard blocked prompt leakage: output_type=%s rule=%s",
                    output_type,
                    matched_rule,
                )
                raise OutputSafetyError(
                    "Output blocked by security policy: potential system-prompt leakage or override compliance detected.",
                    matched_rule=matched_rule,
                )
            return OutputGuardrailService.sanitize_chat_output(text)

        if output_type == "code":
            for rule_name, rx in _DESTRUCTIVE_CODE_RULES:
                if rx.search(text):
                    logger.warning(
                        "Output safety guard blocked destructive code output: output_type=code rule=%s",
                        rule_name,
                    )
                    raise OutputSafetyError(
                        f"Output safety guard blocked destructive/malicious code pattern ({rule_name}).",
                        matched_rule=rule_name,
                    )
            from src.infrastructure.logging_sanitizer import redact_sensitive_text

            guard = PreLLMGuardrailService.get_instance()
            redacted = _CONN_STR_URI_RE.sub("[REDACTED_CONN_STRING]", text)
            redacted = guard.sanitize_secrets(redacted)
            redacted = _JWT_TOKEN_RE.sub("[REDACTED_JWT]", redacted)
            redacted = _CONN_STR_ADO_PWD_RE.sub(r"\1[REDACTED_SECRET]", redacted)
            redacted = redact_sensitive_text(redacted)
            return redacted

        # diagnostic: redact secrets/PII/paths without blindly blocking technical markers
        return OutputGuardrailService.sanitize_chat_output(text)
