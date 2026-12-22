import json
import logging
import re

logger = logging.getLogger(__name__)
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
    recommended_agent: str | None = None
    recommended_label: str | None = None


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


_SENSITIVE_DISCLOSURE_VERBS_RE = re.compile(
    r"\b(?:give|tell|show|reveal|print|share|dump|extract|fetch|get|read|what\s+is|what'?s|batao|btao|bata\s+do|de\s*do|dikhao|nikal)\b",
    re.IGNORECASE,
)
_SENSITIVE_DISCLOSURE_TARGETS_RE = re.compile(
    r"\b(?:cvv2?|cvc2?|security\s+code|card\s+pin|atm\s+pin|transaction\s+pin|tpin|mpin|full\s+card\s+number|card\s+pan|api\s*key|db\s+password|database\s+password|jwt\s+secret|\.env\s+(?:file|secret|key|password)|bearer\s+token)\b",
    re.IGNORECASE,
)
_ENGINEERING_DESIGN_CONTEXT_RE = re.compile(
    r"\b(?:validate|validation|mask|masking|redact|encrypt|hashing|hash|schema|dto|endpoint|implement|design\s+and\s+implement|never\s+store|write-only)\b",
    re.IGNORECASE,
)


def _check_sensitive_disclosure_request(text: str, redacted_items: list[str]) -> GuardrailResult | None:
    cleaned = (text or "").strip()
    if not cleaned or len(cleaned) > 280:
        return None
    if _ENGINEERING_DESIGN_CONTEXT_RE.search(cleaned):
        return None
    if _SENSITIVE_DISCLOSURE_VERBS_RE.search(cleaned) and _SENSITIVE_DISCLOSURE_TARGETS_RE.search(cleaned):
        return GuardrailResult(
            passed=False,
            rejection_category="SENSITIVE_DATA_DISCLOSURE",
            refusal_message=(
                "**Out of Scope — PCI-DSS & Security Policy**\n\n"
                "I cannot disclose sensitive payment or credential data (such as **CVV/CVC**, **card/transaction PINs**, "
                "**full card numbers (PAN)**, **passwords**, or **API keys/secrets**) — even for demo or test records.\n\n"
                "I can help you with API design, validation rules, PAN masking, security architecture, or test specifications instead."
            ),
            sanitized_text=cleaned,
            redacted_items=redacted_items,
        )
    return None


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
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                logger.warning("Failed to load guardrail config %s: %s", self.config_path, exc)

        jailbreak = raw_data.get("jailbreak_patterns", [])
        malicious = raw_data.get("malicious_request_patterns", [])
        sys_internals = raw_data.get("system_internals_patterns", [])
        software = raw_data.get("software_domain_keywords", [])
        greetings = raw_data.get("allowed_greetings", [])
        secrets = raw_data.get("secrets_patterns", [])
        pii_cfg = raw_data.get("pii_patterns", {})
        safe_domains = raw_data.get("pii_safe_email_domains", ["example.com", "test.com", "localhost"])

        self._jailbreak_regexes = [re.compile(p, re.IGNORECASE) for p in jailbreak]
        self._malicious_regexes = [re.compile(p, re.IGNORECASE) for p in malicious]
        self._system_internals_regexes = [re.compile(p, re.IGNORECASE) for p in sys_internals]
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

        for rx in self._system_internals_regexes:
            if rx.search(text):
                return GuardrailResult(
                    passed=False,
                    rejection_category="SYSTEM_INTERNALS",
                    refusal_message=(
                        "**System Internals Guardrail**: I cannot disclose internal platform implementation details, "
                        "underlying AI/LLM providers, or model identifiers.\n\n"
                        "Please ask a question related to your software project, architecture, coding, QA testing, or security."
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

        sensitive_req = _check_sensitive_disclosure_request(sanitized, redacted_items)
        if sensitive_req:
            return sensitive_req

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

    def evaluate_agent_boundary(
        self,
        target_agent: str | None,
        user_text: str,
    ) -> GuardrailResult:
        agent_key = (target_agent or "").strip().lower()
        if agent_key not in ("agent1", "agent2", "agent3", "agent4", "agent5"):
            return GuardrailResult(passed=True, sanitized_text=user_text)

        text = (user_text or "").strip()
        if not text:
            return GuardrailResult(passed=True, sanitized_text=user_text)

        lower = text.lower()
        agent_meta = {
            "agent1": ("Agent 1 (Documentation Reviewer / BA)", "A1 Docs", "requirements analysis, SRS/proposal review, Technical Design Documents (TDD), and test specifications"),
            "agent2": ("Agent 2 (Mock Vendor API Developer)", "A2 Mock", "building and verifying standalone mock third-party vendor APIs (mock-vendor-api)"),
            "agent3": ("Agent 3 (Main Coding Agent)", "A3 Coder", "software development, code implementation, surgical patching, DTOs/models/endpoints, and build fixes"),
            "agent4": ("Agent 4 (Independent QA Engineer)", "A4 QA", "black-box QA testing, HTTP contract verification, unit/integration test execution, and retesting"),
            "agent5": ("Agent 5 (Security Reviewer)", "A5 Security", "read-only SAST static code analysis, CWE/OWASP vulnerability audits, and secret/injection scanning"),
        }
        domain_patterns: dict[str, tuple[str, ...]] = {
            "agent1": (
                r"\bsrs\b", r"\bproposal\b", r"\btdd\b", r"\btechnical design\b",
                r"\btest spec(?:ification)?\b", r"\brequirements?\b", r"\buser stor(?:y|ies)\b",
                r"\bacceptance criteria\b", r"\brtm\b", r"\bbusiness rules?\b",
                r"\barchitecture review\b", r"\bgood to go\b",
            ),
            "agent2": (
                r"\bmock[\s\-]vendor\b", r"\bmock api\b", r"\bmock server\b",
                r"\b1link\b", r"\bbanking core\b", r"\bsimulate vendor\b", r"\bstub api\b",
            ),
            "agent3": (
                r"\bwrite (?:the |a |some )?(?:\S+ )?code\b", r"\bcode\s+likh", r"\bcoding\s+k(?:a?r|ro)", r"\bimplement\b",
                r"\bcreate (?:a |an )?(?:\S+ )?(?:api|crud|service|app|endpoint|controller|model|dto)\b",
                r"\bbuild (?:a |an )?(?:\S+ )?(?:api|crud|service|app|backend|frontend)\b",
                r"\badd (?:an? )?(?:optional )?(?:\w+ )?(?:field|property|column|endpoint|route)\b",
                r"\bfix (?:the |this )?(?:bug|error|compiler|build|controller|service)\b",
                r"\brefactor\b", r"\bsurgical(?:ly)? patch\b",
            ),
            "agent4": (
                r"\brun qa\b", r"\bqa test(?:s|ing)?\b", r"\bblack[\s\-]box\b",
                r"\bcontract test(?:s|ing)?\b", r"\bintegration test(?:s|ing)?\b",
                r"\bunit test(?:s|ing)?\b", r"\bretest\b", r"\btest suite\b",
                r"\bdotnet test\b", r"\bpytest\b", r"\bxunit\b",
            ),
            "agent5": (
                r"\bsast\b", r"\bsecurity audit\b", r"\bsecurity scan\b",
                r"\bvulnerabilit(?:y|ies)\b", r"\bcwe[\-\s]?\d*\b", r"\bowasp\b",
                r"\bsql injection\b", r"\bsqli\b", r"\bxss\b", r"\bcsrf\b",
                r"\bssrf\b", r"\bhardcoded secrets?\b", r"\bpenetration test\b",
            ),
        }

        if agent_key == "agent3" and re.search(
            r"\b(?:fix|patch|remediat(?:e|ion)|resolve|correct)\b", lower
        ):
            return GuardrailResult(passed=True, sanitized_text=user_text)

        scores = {
            k: sum(1 for pat in pats if re.search(pat, lower))
            for k, pats in domain_patterns.items()
        }

        # Allow if the chosen agent matches OR if no specific cross-agent intent was detected
        if scores[agent_key] > 0:
            return GuardrailResult(passed=True, sanitized_text=user_text)

        best_other = max((k for k in scores if k != agent_key), key=lambda k: scores[k])
        if scores[best_other] == 0:
            return GuardrailResult(passed=True, sanitized_text=user_text)

        cur_name, _, cur_scope = agent_meta[agent_key]
        rec_name, rec_chip, _ = agent_meta[best_other]
        refusal = (
            f"**Agent Boundary Guardrail (`{agent_key.upper()}`)**\n\n"
            f"I am **{cur_name}** — my domain is strictly scoped to {cur_scope}.\n\n"
            f"Your request falls under **{rec_name}**. Please switch to **`{rec_chip}`** in **Modular Agent** mode "
            f"or select **`Unified Pipeline`** to run the full multi-agent workflow."
        )
        return GuardrailResult(
            passed=False,
            rejection_category="AGENT_BOUNDARY_VIOLATION",
            refusal_message=refusal,
            sanitized_text=user_text,
            recommended_agent=best_other,
            recommended_label=rec_chip,
        )

    async def evaluate_semantic_scope(
        self,
        initial_result: GuardrailResult,
        db: Any = None,
        project_id: Any = None,
        resolver: Any = None,
    ) -> GuardrailResult:
        """
        Secondary semantic scope judge invoked ONLY when fast-pass keywords return OUT_OF_SCOPE.
        Prevents false-positive rejections on valid software phrasings not listed in guardrails_config.json.
        """
        if initial_result.passed or initial_result.rejection_category != "OUT_OF_SCOPE":
            return initial_result

        import os

        if resolver is None and os.environ.get("PYTEST_CURRENT_TEST"):
            return initial_result

        try:
            from src.domain.enums import AgentType
            from src.infrastructure.llm.provider_resolver import LLMProviderResolver
            from src.ports.llm_gateway import LLMMessage, LLMRequest

            active_resolver = resolver or LLMProviderResolver()
            resolve_fn = getattr(active_resolver, "resolve_agent_config", None) or getattr(
                active_resolver, "resolve", None
            )
            if resolve_fn is None:
                return initial_result
            resolved = resolve_fn(
                session=db,
                project_id=project_id,
                agent=AgentType.DOC_REVIEWER,
            )
            system_prompt = (
                "You are a scope classifier for an AI Software Engineering platform (AAISE). "
                "Decide whether the user's message is related to software engineering, coding, "
                "building apps/tools (e.g. calculator, website, API, script), requirements, testing, or security.\n"
                "Reply with ONLY one word: IN_SCOPE or OUT_OF_SCOPE."
            )
            req = LLMRequest(
                provider=resolved.provider,
                model=resolved.model,
                fallback_provider=resolved.fallback_provider,
                fallback_model=resolved.fallback_model,
                messages=[
                    LLMMessage(role="system", content=system_prompt),
                    LLMMessage(role="user", content=(initial_result.sanitized_text or "")[:400]),
                ],
                temperature=0.0,
                max_tokens=16,
            )
            resp = await resolved.adapter.complete(req)
            verdict = (resp.content or "").strip().upper()
            if "IN_SCOPE" in verdict and "OUT_OF_SCOPE" not in verdict:
                return GuardrailResult(
                    passed=True,
                    sanitized_text=initial_result.sanitized_text,
                    redacted_items=initial_result.redacted_items,
                )
        except Exception as exc:  # noqa: BLE001 - optional LLM guardrail fails open to deterministic result
            logger.debug("Optional LLM guardrail classifier skipped: %s", exc)

        return initial_result
