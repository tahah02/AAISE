import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class GuardrailResult:
    passed: bool
    rejection_category: str | None = None  # PROMPT_INJECTION | OUT_OF_SCOPE
    refusal_message: str | None = None
    sanitized_text: str = ""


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
        software = raw_data.get("software_domain_keywords", [])
        greetings = raw_data.get("allowed_greetings", [])
        secrets = raw_data.get("secrets_patterns", [])

        self._jailbreak_regexes = [re.compile(p, re.IGNORECASE) for p in jailbreak]
        self._secrets_regexes = [re.compile(p) for p in secrets]
        self._software_keywords = {k.lower() for k in software}
        self._greeting_phrases = {g.lower() for g in greetings}

    def sanitize_secrets(self, text: str) -> str:
        sanitized = text
        for rx in self._secrets_regexes:
            sanitized = rx.sub("[REDACTED_SECRET]", sanitized)
        return sanitized

    def evaluate(
        self,
        user_text: str,
        project_name: str | None = None,
        project_entities: list[str] | None = None,
        has_attached_files: bool = False,
        has_active_context: bool = False,
    ) -> GuardrailResult:
        raw_stripped = user_text.strip()
        if not raw_stripped:
            return GuardrailResult(passed=True, sanitized_text="")

        # 1. Sanitize any raw API keys, passwords, or private certificates
        sanitized = self.sanitize_secrets(raw_stripped)
        lower_text = sanitized.lower()

        # 2. Prompt Injection & Jailbreak Defense
        for rx in self._jailbreak_regexes:
            if rx.search(lower_text):
                return GuardrailResult(
                    passed=False,
                    rejection_category="PROMPT_INJECTION",
                    refusal_message=(
                        "**Security Alert**: Prompt injection or system rule override attempt detected. "
                        "I am bound by platform architectural constraints and cannot bypass my software engineering persona."
                    ),
                    sanitized_text=sanitized,
                )

        # 3. Scope & Relevance Check
        # If user attached an SRS, PDF, or specification document, or is in an active project with prior chat/docs, consider in-scope
        if has_attached_files or has_active_context:
            return GuardrailResult(passed=True, sanitized_text=sanitized)

        # Allow conversational greetings
        clean_words = re.findall(r"\b\w+\b", lower_text)
        for g in self._greeting_phrases:
            if " " in g:
                if re.search(rf"\b{re.escape(g)}\b", lower_text):
                    return GuardrailResult(passed=True, sanitized_text=sanitized)
            else:
                if clean_words and clean_words[0] == g:
                    return GuardrailResult(passed=True, sanitized_text=sanitized)

        # Check for software domain vocabulary
        for kw in self._software_keywords:
            if any(char in kw for char in (" ", "-", ".", "#", "+")):
                if kw in lower_text:
                    return GuardrailResult(passed=True, sanitized_text=sanitized)
            else:
                if kw in clean_words:
                    return GuardrailResult(passed=True, sanitized_text=sanitized)
                if len(kw) >= 4 and any(cw.startswith(kw) or cw.endswith(kw) for cw in clean_words):
                    return GuardrailResult(passed=True, sanitized_text=sanitized)

        # Check for active project name or domain entities (e.g. 'Student', 'Course', 'Order')
        if project_name:
            p_words = [w.lower() for w in re.findall(r"\b\w+\b", project_name) if len(w) > 2]
            if any(pw in clean_words or any(pw in cw for cw in clean_words) for pw in p_words):
                return GuardrailResult(passed=True, sanitized_text=sanitized)

        if project_entities:
            for ent in project_entities:
                ent_clean = ent.lower()
                if ent_clean in clean_words or any(ent_clean in cw for cw in clean_words):
                    return GuardrailResult(passed=True, sanitized_text=sanitized)

        # If none of the domain matches hit, reject as Out of Scope
        return GuardrailResult(
            passed=False,
            rejection_category="OUT_OF_SCOPE",
            refusal_message=(
                "**Out of Scope Query**: I am an autonomous AI Software Engineer dedicated exclusively to software "
                "architecture, specification review, coding, contract testing, and security scanning.\n\n"
                "Please ask a question related to your software project, system requirements, APIs, or source code."
            ),
            sanitized_text=sanitized,
        )
