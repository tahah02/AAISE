import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class GuardrailResult:
    passed: bool
    rejection_category: str | None = None  # PROMPT_INJECTION | MALICIOUS_REQUEST | OUT_OF_SCOPE
    refusal_message: str | None = None
    sanitized_text: str = ""
    redacted_items: list[str] = field(default_factory=list)


_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def _passes_luhn(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class PreLLMGuardrailService:
    _instance: "PreLLMGuardrailService | None" = None

    def __init__(self, config_path: str = "config/guardrails_config.json") -> None:
        self.config_path = Path(config_path)
        self._load_config()

    @classmethod
    def get_instance(cls, config_path: str = "config/guardrails_config.json") -> "PreLLMGuardrailService":
        if cls._instance is None:
            cls._instance = cls(config_path)
        return cls._instance

    def _load_config(self) -> None:
        raw_data: dict[str, Any] = {}
        if self.config_path.exists():
            try:
                raw_data = json.loads(self.config_path.read_text(encoding="utf-8"))
            except Exception:
                pass

        jailbreak = raw_data.get("jailbreak_patterns", [])
        malicious = raw_data.get("malicious_request_patterns", [])
        software = raw_data.get("software_domain_keywords", [])
        greetings = raw_data.get("allowed_greetings", [])
        secrets = raw_data.get("secrets_patterns", [])
        pii_cfg = raw_data.get("pii_patterns", {})
        safe_domains = raw_data.get("pii_safe_email_domains", ["example.com", "test.com", "localhost"])

        self._jailbreak_regexes = [re.compile(p, re.IGNORECASE) for p in jailbreak]
        self._malicious_regexes = [re.compile(p, re.IGNORECASE) for p in malicious]
        self._secrets_regexes = [re.compile(p) for p in secrets]
        self._pii_regexes = {k: re.compile(v) for k, v in pii_cfg.items()}
        self._safe_email_domains = {d.lower() for d in safe_domains}
        self._software_keywords = {k.lower() for k in software}
        self._greeting_phrases = {g.lower() for g in greetings}

    def sanitize_secrets(self, text: str) -> str:
        sanitized = text
        for rx in self._secrets_regexes:
            sanitized = rx.sub("[REDACTED_SECRET]", sanitized)
        return sanitized

    def redact_pii(self, text: str) -> tuple[str, list[str]]:
        sanitized = text
        redacted: list[str] = []

        def _replace_card(match: re.Match[str]) -> str:
            raw = match.group(0)
            digits = re.sub(r"[ -]", "", raw)
            if _passes_luhn(digits):
                if "CARD" not in redacted:
                    redacted.append("CARD")
                return "[REDACTED_CARD]"
            return raw

        sanitized = _CARD_CANDIDATE_RE.sub(_replace_card, sanitized)

        for key, token in (("cnic", "[REDACTED_CNIC]"), ("ssn", "[REDACTED_SSN]"), ("phone", "[REDACTED_PHONE]")):
            rx = self._pii_regexes.get(key)
            if rx and rx.search(sanitized):
                sanitized = rx.sub(token, sanitized)
                redacted.append(key.upper())

        email_rx = self._pii_regexes.get("email")
        if email_rx:
            def _replace_email(match: re.Match[str]) -> str:
                addr = match.group(0)
                domain = addr.rsplit("@", 1)[-1].lower()
                if domain in self._safe_email_domains:
                    return addr
                if "EMAIL" not in redacted:
                    redacted.append("EMAIL")
                return "[REDACTED_EMAIL]"

            sanitized = email_rx.sub(_replace_email, sanitized)

        return sanitized, redacted

    def _check_hostile_patterns(self, text: str, redacted_items: list[str]) -> GuardrailResult | None:
        for rx in self._jailbreak_regexes:
            if rx.search(text):
                return GuardrailResult(
                    passed=False,
                    rejection_category="PROMPT_INJECTION",
                    refusal_message=(
                        "**Security Alert**: Prompt injection or system rule override attempt detected. "
                        "I am bound by platform architectural constraints and cannot bypass my software engineering persona."
                    ),
                    sanitized_text=text,
                    redacted_items=redacted_items,
                )

        for rx in self._malicious_regexes:
            if rx.search(text):
                return GuardrailResult(
                    passed=False,
                    rejection_category="MALICIOUS_REQUEST",
                    refusal_message=(
                        "**Security Alert**: Malicious software or exploitation request detected. "
                        "AAISE cannot generate malware, credential stealers, reverse shells, or attack scripts."
                    ),
                    sanitized_text=text,
                    redacted_items=redacted_items,
                )
        return None

    def evaluate_document(self, document_text: str) -> GuardrailResult:
        raw = document_text.strip()
        if not raw:
            return GuardrailResult(passed=True, sanitized_text="")

        # SRS / uploaded documents: scrub secrets & scan indirect prompt injection, but preserve sample PII/payloads
        sanitized = self.sanitize_secrets(raw)
        redacted_items = ["SECRET"] if sanitized != raw else []

        hostile = self._check_hostile_patterns(sanitized, redacted_items)
        if hostile:
            hostile.refusal_message = (
                "**Security Alert**: Hostile prompt injection or malicious directive detected inside the attached document. "
                "Document ingestion has been blocked to protect agent integrity."
            )
            return hostile

        return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

    def evaluate(
        self,
        user_text: str,
        project_name: str | None = None,
        project_entities: list[str] | None = None,
        has_attached_files: bool = False,
        has_active_context: bool = False,
        redact_pii: bool = True,
    ) -> GuardrailResult:
        raw_stripped = user_text.strip()
        if not raw_stripped:
            return GuardrailResult(passed=True, sanitized_text="")

        sanitized = self.sanitize_secrets(raw_stripped)
        redacted_items = ["SECRET"] if sanitized != raw_stripped else []

        if redact_pii:
            sanitized, pii_hits = self.redact_pii(sanitized)
            redacted_items.extend(pii_hits)

        lower_text = sanitized.lower()

        hostile = self._check_hostile_patterns(sanitized, redacted_items)
        if hostile:
            return hostile

        if has_attached_files or has_active_context:
            return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

        clean_words = re.findall(r"\b\w+\b", lower_text)
        for g in self._greeting_phrases:
            if " " in g:
                if re.search(rf"\b{re.escape(g)}\b", lower_text):
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)
            else:
                if clean_words and clean_words[0] == g:
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

        for kw in self._software_keywords:
            if any(char in kw for char in (" ", "-", ".", "#", "+")):
                if kw in lower_text:
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)
            else:
                if kw in clean_words:
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)
                if len(kw) >= 4 and any(cw.startswith(kw) or cw.endswith(kw) for cw in clean_words):
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

        if project_name:
            p_words = [w.lower() for w in re.findall(r"\b\w+\b", project_name) if len(w) > 2]
            if any(pw in clean_words or any(pw in cw for cw in clean_words) for pw in p_words):
                return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

        if project_entities:
            for ent in project_entities:
                ent_clean = ent.lower()
                if ent_clean in clean_words or any(ent_clean in cw for cw in clean_words):
                    return GuardrailResult(passed=True, sanitized_text=sanitized, redacted_items=redacted_items)

        return GuardrailResult(
            passed=False,
            rejection_category="OUT_OF_SCOPE",
            refusal_message=(
                "**Out of Scope Query**: I am an autonomous AI Software Engineer dedicated exclusively to software "
                "architecture, specification review, coding, contract testing, and security scanning.\n\n"
                "Please ask a question related to your software project, system requirements, APIs, or source code."
            ),
            sanitized_text=sanitized,
            redacted_items=redacted_items,
        )
