import io
import re
import uuid
from pathlib import Path
from typing import Any

import pdfplumber
from sqlalchemy.orm import Session

from src.infrastructure.db.models import ConversationORM, MessageORM, ProjectORM

GREETING_WORDS = {
    "hi",
    "hello",
    "hey",
    "heyy",
    "hiii",
    "salam",
    "assalam",
    "assalam o alaikum",
    "aoa",
    "good morning",
    "good evening",
    "good afternoon",
    "hola",
    "kese ho",
    "kaise ho",
    "kya haal hai",
    "kya hal hai",
    "what's up",
    "whats up",
    "sup",
    "yo",
    "test",
    "testing",
    "hi there",
    "hello there",
    "how are you",
    "who are you",
    "help",
    "ok",
    "okay",
    "thanks",
    "thank you",
    "bye",
    "goodbye",
}

TECHNICAL_KEYWORDS = {
    "api",
    "app",
    "crud",
    "endpoint",
    "backend",
    "frontend",
    "fastapi",
    "dotnet",
    "c#",
    "csharp",
    "python",
    "sqlite",
    "postgres",
    "sql",
    "database",
    "service",
    "system",
    "controller",
    "repository",
    "auth",
    "login",
    "jwt",
    "model",
    "build",
    "create",
    "develop",
    "implement",
    "spec",
    "srs",
    "requirements",
    "entity",
    "microservice",
}

CONTINUATION_WORDS = {
    "continue", "proceed", "go ahead", "start", "proceed with build",
    "start coding", "write code", "code", "build", "build it", "approve",
    "approved", "yes", "ok", "okay", "chalo", "kro", "kardo", "kar do",
    "shuru karo", "next", "run"
}

GIT_URL_REGEX = re.compile(
    r"https?://(?:www\.)?(?:github\.com|gitlab\.com)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?"
)

RUN_PROJECT_PATTERNS = [
    r"\brun\b.*\b(project|server|app|backend|frontend|service)\b",
    r"\bstart\b.*\b(project|server|app|backend|frontend|service)\b",
    r"\blaunch\b.*\b(project|server|app|backend|frontend|service)\b",
    r"\b(chala\s*do|chalao|chalayein|chalaen)\b",
    r"\b(run\s*karo|start\s*karo)\b",
]

STOP_PROJECT_PATTERNS = [
    r"\bstop\b.*\b(project|server|app|backend|frontend|service)\b",
    r"\bkill\b.*\b(project|server|app|backend|frontend|service)\b",
    r"\b(band\s*karo|rok\s*do|stop\s*karo)\b",
]

FRAMEWORK_CLARIFICATION_PROMPT = (
    "### Tech Stack Selection Required\n\n"
    "Select your preferred runtime and framework before architecture synthesis begins:\n\n"
    "1. **.NET 8 (C#)** — ASP.NET Core Web API (Clean / N-Tier Architecture, EF Core & xUnit)\n"
    "2. **Python** — FastAPI (Async REST API, SQLAlchemy 2.x & Pydantic v2)\n"
    "3. **TypeScript / Node.js** — Next.js / Express REST API\n\n"
    "*Reply with your selection (e.g. \"Python\", \".NET\", or \"2\") to continue.*"
)


def clean_git_url(raw_url: str) -> str:
    url = raw_url.rstrip(".,;!?:")
    if not url.endswith(".git"):
        url = url + ".git"
    return url


def is_conversational_or_greeting(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return True

    cleaned = raw.lower().rstrip("!.,? \t\n")
    alpha_only = re.sub(r"[^a-zA-Z\s]", "", cleaned).strip()

    if cleaned in CONTINUATION_WORDS or alpha_only in CONTINUATION_WORDS:
        return False
    if any(w in cleaned for w in ("continue", "proceed", "start coding", "build")):
        return False

    if cleaned in GREETING_WORDS or alpha_only in GREETING_WORDS:
        return True

    words = re.findall(r"[a-zA-Z0-9_#+]+", cleaned)
    return bool(len(words) <= 3 and not any(w in TECHNICAL_KEYWORDS for w in words))


def extract_text_from_file(filename: str, content: bytes) -> str:
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        try:
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                extracted = []
                for idx, page in enumerate(pdf.pages, start=1):
                    txt = page.extract_text(layout=True) or page.extract_text() or ""
                    tables = page.extract_tables()

                    if tables:
                        table_strs = []
                        for t in tables:
                            clean_rows = [
                                " | ".join([cell if cell else "" for cell in row])
                                for row in t
                                if any(row)
                            ]
                            if clean_rows:
                                table_strs.append("\n".join(clean_rows))

                        if table_strs:
                            txt += "\n\nTables:\n" + "\n\n".join(table_strs)

                    if txt.strip():
                        extracted.append(f"--- Page {idx} ---\n{txt}")

                return "\n\n".join(extracted)
        except Exception as e:  # noqa: BLE001 - PDF parser may raise varied backend errors
            return f"[Error parsing PDF {filename}: {e}]"
    else:
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError:
            return content.decode("latin-1", errors="replace")


def detect_frontend_framework(text: str) -> str | None:
    if not text:
        return None
    m = re.search(r"frontend\s*:\s*([^,\n]+)", text, re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        if val and not val.lower().startswith("none"):
            return val
    return None


def detect_target_framework(text: str, default: str | None = None) -> str | None:
    # If the user explicitly labeled "Backend: ... , Frontend: ...", strip the Frontend segment
    # so backend detection never gets confused by "Frontend: Next.js (React)"
    backend_only_text = re.sub(r",?\s*frontend\s*:\s*[^,\n]+", "", text or "", flags=re.IGNORECASE)
    lower = backend_only_text.lower().strip()

    clean = re.sub(r"[\s\(\)\/]+", "", lower).rstrip(".!?,")
    if clean in ("1", "option1", "choice1", ".net", "dotnet", "c#", "csharp", "asp.net", ".netc#", "c#.net", ".net(c#)"):
        return "DOTNET_CSHARP"
    if clean in ("2", "option2", "choice2", "python", "fastapi"):
        return "PYTHON_FASTAPI"
    if clean in ("3", "option3", "choice3", "typescript", "node", "nodejs", "next", "nextjs"):
        return "TYPESCRIPT_NEXTJS"

    # Also support leading choice numbers in multi-answer replies like "2, sqlite, layered"
    leading_choice = re.match(r"^(?:option\s*|choice\s*)?([123])(?:\b|[\s,;:/\-])", lower)
    if leading_choice:
        choice_map = {"1": "DOTNET_CSHARP", "2": "PYTHON_FASTAPI", "3": "TYPESCRIPT_NEXTJS"}
        return choice_map[leading_choice.group(1)]

    dotnet_patterns = [
        r"\basp\.net\b",
        r"(?<![a-z0-9])c#(?![a-z0-9])",
        r"\bcsharp\b",
        r"(?<![a-z0-9])\.net\d*\b",
        r"\bdotnet\b",
        r"\bef core\b",
        r"\bentity framework\b",
        r"\bxunit\b",
        r"\bnunit\b",
    ]
    dotnet_score = sum(len(re.findall(p, lower)) for p in dotnet_patterns)

    python_patterns = [
        r"\bfastapi\b",
        r"\bpydantic\b",
        r"\bsqlalchemy\b",
        r"\bpython\b",
        r"\bflask\b",
        r"\bdjango\b",
        r"\bpytest\b",
        r"\buvicorn\b",
    ]
    python_score = sum(len(re.findall(p, lower)) for p in python_patterns)

    ruby_patterns = [r"\bruby on rails\b", r"\brails\b", r"\bruby\b", r"\brspec\b", r"\bgemfile\b"]
    ruby_score = sum(len(re.findall(p, lower)) for p in ruby_patterns)

    next_patterns = [
        r"\bnext\.js\b",
        r"\bnextjs\b",
        r"\breact\b",
        r"\btypescript\b",
        r"\bnode\.?js\b",
        r"\bexpress(?:\.js)?\b",
        r"\btailwind\b",
        r"\blucide\b",
        r"\bfrontend portal\b",
        r"\bclient component\b",
    ]
    next_score = sum(len(re.findall(p, lower)) for p in next_patterns)

    vue_patterns = [r"\bvue\b", r"\bnuxt\b", r"\bvuejs\b"]
    vue_score = sum(len(re.findall(p, lower)) for p in vue_patterns)

    angular_patterns = [r"\bangular\b"]
    angular_score = sum(len(re.findall(p, lower)) for p in angular_patterns)

    svelte_patterns = [r"\bsvelte\b", r"\bsveltekit\b"]
    svelte_score = sum(len(re.findall(p, lower)) for p in svelte_patterns)

    scores = {
        "DOTNET_CSHARP": dotnet_score,
        "PYTHON_FASTAPI": python_score,
        "RUBY_RAILS": ruby_score,
        "TYPESCRIPT_NEXTJS": next_score,
        "VUE_NUXT": vue_score,
        "ANGULAR": angular_score,
        "SVELTE": svelte_score,
    }
    best = max(scores, key=lambda k: scores[k])
    if scores[best] > 0:
        return best
    return default


def detect_database_engine(text: str) -> str | None:
    lower = (text or "").lower()
    if re.search(r"\bsqlite3?\b|\bsqllite\b", lower):
        return "SQLite"
    if re.search(r"\bpostgres(?:ql)?\b", lower):
        return "PostgreSQL"
    if re.search(r"\bsql\s*server\b|\bmssql\b", lower):
        return "SQL Server"
    if re.search(r"\bmysql\b|\bmariadb\b", lower):
        return "MySQL"
    if re.search(r"\bmongodb\b|\bmongo\b", lower):
        return "MongoDB"
    return None


def detect_architecture_style(text: str) -> str | None:
    lower = (text or "").lower()
    if re.search(r"\bclean\s+arch|\bhexagonal\b|\bonion\s+arch", lower):
        return "Clean / Hexagonal Architecture"
    if re.search(r"\bmonolith(?:ic)?\b|\bn-?tier\b|\blayered\b|\bmvc\b", lower):
        return "Monolithic / Layered Architecture"
    if re.search(r"\bmicroservices?\b", lower):
        return "Microservices Architecture"
    return None


def build_clarification_prompt(requirement_text: str, detected_framework: str | None) -> str:
    missing_db = detect_database_engine(requirement_text) is None
    missing_arch = detect_architecture_style(requirement_text) is None

    lines = [
        "#### Tech Stack Selection Required",
        "",
        "Before Agent 1 generates the Technical Design Document (TDD), please confirm the following missing technical choices:",
        "",
    ]
    if detected_framework is None:
        lines.extend([
            "**1. Target Tech Stack / Framework:**",
            "- **1. `.NET (C#)`** — ASP.NET Core Web API (EF Core & xUnit)",
            "- **2. `Python (FastAPI)`** — Async REST API with SQLAlchemy & pytest *(Recommended for multi-module systems)*",
            "- **3. `TypeScript / Node.js`** — Next.js / Express API",
            "",
        ])
    if missing_db:
        lines.extend([
            "**2. Database Engine:**",
            "- **`SQLite`** *(Recommended — zero-setup local file persistence)* | **`PostgreSQL`** | **`SQL Server`**",
            "",
        ])
    if missing_arch:
        lines.extend([
            "**3. Architecture Style:**",
            "- **`Monolithic / Layered`** *(Controller → Service → Repository)* | **`Clean / Hexagonal`**",
            "",
        ])
    lines.append(
        '> Reply with your choices — e.g. `Python, SQLite, Layered`, `.NET, SQLite`, or `2` to proceed (unspecified database/architecture defaults to SQLite & Layered).'
    )
    return "\n".join(lines)


def is_client_extension_intent(text: str) -> bool:
    lower = text.lower()
    client_patterns = [
        r"\bfrontend\b",
        r"\bfront-end\b",
        r"\bfront end\b",
        r"\bclient app\b",
        r"\buser interface\b",
        r"\bweb app\b",
        r"\bweb portal\b",
        r"\bdashboard\b",
        r"\bmobile app\b",
        r"\bgui\b",
    ]
    return any(re.search(p, lower) for p in client_patterns)


def is_qa_explanation_query(user_text: str) -> bool:
    t = user_text.strip().lower()
    if not t or len(t) < 3:
        return False

    cleaned = t.rstrip("!.,? \t\n")
    alpha_only = re.sub(r"[^a-zA-Z\s]", "", cleaned).strip()
    if cleaned in GREETING_WORDS or alpha_only in GREETING_WORDS:
        return False

    if GIT_URL_REGEX.findall(user_text) or any(re.search(pat, user_text, re.IGNORECASE) for pat in RUN_PROJECT_PATTERNS):
        return False

    spec_or_build_directives = (
        "make tdd", "create tdd", "generate tdd", "build tdd", "write tdd",
        "make unit test", "create unit test", "generate unit test", "write unit test",
        "make test spec", "create test spec", "generate test spec", "write test spec",
        "make spec", "create spec", "generate spec", "write spec",
        "make technical design", "generate technical design", "create technical design",
    )
    if any(k in t for k in spec_or_build_directives):
        return False

    action_keywords = (
        "correct that", "correct this", "fix that", "fix this", "fix it", "correct it",
        "remove endpoint", "remove the endpoint", "change route", "change the route",
        "update route", "update the route", "update code", "change code", "fix the issue",
        "remove get", "delete endpoint", "fix error", "fix the error", "correct the route",
        "can you correct", "can you fix", "please fix", "please correct", "make it work",
        "retest", "re-test", "run qa", "run test", "run tests", "test again", "qa again",
        "retest again", "retest with qa", "test with qa",
        "start working", "work on this", "work on it", "start this", "start project",
        "begin working", "get started", "proceed with this", "shuru karo", "kaam shuru",
        "can you build", "could you build", "would you build", "build this", "build it",
        "build the app", "build the api", "build for me", "implement this", "create this",
        "develop this",
    )
    if any(k in t for k in action_keywords):
        return False

    imperative_build_starts = (
        "build", "implement", "develop", "code ", "create app", "generate tdd", 
        "start build", "proceed with build", "run workflow", "please implement"
    )
    if any(t.startswith(b) for b in imperative_build_starts) and not t.endswith("?"):
        return False

    qa_prefixes = (
        "explain", "what is", "what does", "what are", "what's", "why is", "why does",
        "why did", "why do", "how is", "how does", "how do", "how can", "how to",
        "where is", "which ", "tell me", "describe", "clarify", "summarize",
        "can you explain", "could you explain", "detail ", "help me understand",
        "review", "analyse", "analyze", "check", "verify", "what about",
        "is there", "are there", "does it", "can you", "could you", "would you",
        "give me feedback", "feedback on", "walk me through", "overview of"
    )
    if any(t.startswith(p) for p in qa_prefixes):
        return True

    if re.search(r"\b(point|section|clause|requirement|req|item|rule)\s*(no\.?|number|#)?\s*\d+\b", t, re.IGNORECASE):
        return True

    if "srs" in t and ("explain" in t or "tell" in t or "what" in t or "about" in t or "review" in t or "?" in t):
        return True

    return bool(t.endswith("?"))


def is_explicit_build_command(user_text: str) -> bool:
    if not user_text or not user_text.strip():
        return True

    t = user_text.strip().lower()

    if is_qa_explanation_query(user_text):
        return False

    if "please implement the attached" in t or "implement the attached" in t:
        return True

    spec_or_build_directives = (
        "make tdd", "create tdd", "generate tdd", "build tdd", "write tdd",
        "make unit test", "create unit test", "generate unit test", "write unit test",
        "make test spec", "create test spec", "generate test spec", "write test spec",
        "make spec", "create spec", "generate spec", "write spec",
        "make technical design", "generate technical design", "create technical design",
    )
    if any(k in t for k in spec_or_build_directives):
        return True

    build_keywords = (
        "build",
        "implement",
        "develop",
        "make",
        "make tdd",
        "make spec",
        "create",
        "create api",
        "create app",
        "create backend",
        "make api",
        "make backend",
        "generate tdd",
        "generate spec",
        "start build",
        "proceed with build",
        "code this",
        "start working",
        "work on this",
        "work on it",
        "start this",
        "start project",
        "begin working",
        "get started",
        "proceed with this",
        "shuru karo",
        "kaam shuru",
        "run pipeline",
        "start workflow",
        "correct that",
        "correct this",
        "fix that",
        "fix this",
        "fix it",
        "correct it",
        "remove endpoint",
        "change route",
        "update route",
        "update code",
        "can you correct",
        "can you fix",
    )
    return any(k in t for k in build_keywords)


_NON_CODE_ENTRIES = {".git", ".gitignore", "README.md", ".aaise_project_id"}


def is_clarification_required(
    project: ProjectORM | None,
    detected_framework: str | None,
) -> bool:
    if detected_framework is not None:
        return False
    if not project:
        return True
    saved_fw = (getattr(project, "target_framework", None) or "").strip().upper()
    if saved_fw and saved_fw != "UNSPECIFIED":
        return False
    from src.domain.workspace_utils import resolve_project_workspace

    proj_channel_app = resolve_project_workspace(project.id, project_name=project.name) / "channel-app"
    code_exists = proj_channel_app.exists() and any(
        entry.name not in _NON_CODE_ENTRIES for entry in proj_channel_app.iterdir()
    )
    return not code_exists


def check_is_answering_clarification(
    db: Session,
    project: ProjectORM | None,
    user_text: str,
) -> tuple[bool, str, str | None]:
    if not project:
        return False, user_text, None

    conv = db.query(ConversationORM).filter_by(project_id=project.id).first()
    if not conv:
        return False, user_text, None

    last_assistant_msg = (
        db.query(MessageORM)
        .filter_by(conversation_id=conv.id, sender_type="assistant")
        .order_by(MessageORM.created_at.desc())
        .first()
    )

    if not last_assistant_msg or "Tech Stack Selection Required" not in (last_assistant_msg.content or ""):
        return False, user_text, None

    ans_framework = detect_target_framework(user_text)
    ans_frontend = detect_frontend_framework(user_text)
    ans_db = detect_database_engine(user_text)
    ans_arch = detect_architecture_style(user_text)
    if not ans_framework:
        return False, user_text, None

    project.target_framework = ans_framework
    db.commit()

    prev_user_msg = (
        db.query(MessageORM)
        .filter_by(conversation_id=conv.id, sender_type="user")
        .order_by(MessageORM.created_at.desc())
        .first()
    )
    base_prompt = prev_user_msg.content if prev_user_msg else user_text

    # Re-attach persisted SRS document if user originally uploaded an SRS PDF before clarification
    from src.domain.workspace_utils import resolve_project_workspace

    srs_path = resolve_project_workspace(project.id, project_name=project.name) / "docs" / "SRS.md"
    if srs_path.exists():
        try:
            srs_text = srs_path.read_text(encoding="utf-8").strip()
            if srs_text and srs_text[:120] not in base_prompt:
                base_prompt = f"{base_prompt}\n\n## Attached Specifications:\n\n{srs_text}"
        except OSError:
            srs_text = ""

    tags = [f"[Target Framework: {ans_framework}]"]
    if ans_frontend:
        tags.append(f"[Frontend Stack: {ans_frontend}]")
    if ans_db:
        tags.append(f"[Database Engine: {ans_db}]")
    if ans_arch:
        tags.append(f"[Architecture Style: {ans_arch}]")

    updated_req = f"{base_prompt}\n\n" + "\n".join(tags)
    return True, updated_req, ans_framework


_CODE_FIX_RE = re.compile(
    r"\b(fix|correct|patch|remediate|resolve|repair|debug|theek\s+k(?:a?r|ro))\b.{0,80}"
    r"\b(code|bug|bugs|issue|issues|error|errors|defect|defects|failure|failures|test|tests|qa|blackbox|endpoint|controller|service|build|compile|it-\d+|ut-\d+|mt-\d+)\b",
    re.IGNORECASE | re.DOTALL,
)
_GREENFIELD_START_RE = re.compile(
    r"^\s*(?:design\s+and\s+implement|build\s+(?:a|an|me)\b|create\s+(?:a|an|me)\b|develop\s+(?:a|an)\b)",
    re.IGNORECASE,
)


def is_code_fix_intent(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned or _GREENFIELD_START_RE.search(cleaned):
        return False
    return bool(_CODE_FIX_RE.search(cleaned))


def analyze_requirement_gaps_for_discovery(user_requirement: str) -> str | None:
    """Detect critical requirement loopholes before Agent 1 generates a full TDD."""
    req = (user_requirement or "").strip()
    if not req or "[Discovery Clarifications]:" in req:
        return None
    from src.application.agents.doc_reviewer import detect_requirement_loopholes

    loopholes = detect_requirement_loopholes(req)
    if not loopholes:
        return None

    lines = [
        "#### Requirement Discovery & Clarification",
        "",
        "Before Agent 1 designs the Technical Design Document (TDD), I spotted a few architectural gaps in your requirements:",
        "",
    ]
    for idx, gap in enumerate(loopholes[:4], 1):
        lines.append(f"**{idx}. {gap['category']}**")
        lines.append(f"- {gap['detail']}")
        lines.append(f"- *Default if skipped:* {gap['assumption']}")
        lines.append("")
    lines.append("> Reply with your preferences below, or click **Skip & Use Smart Defaults** to proceed immediately.")
    return "\n".join(lines)


async def analyze_requirement_gaps_for_discovery_llm(
    user_requirement: str,
    *,
    srs_text: str = "",
    db: Session | None = None,
    project_id: uuid.UUID | None = None,
    resolver: object | None = None,
) -> str | None:
    """
    Domain-agnostic Pre-TDD Smart Discovery powered by the configured Agent 1 LLM.
    Reads the user prompt and any uploaded SRS/BRD document (Cards, Transfers, Healthcare, etc.)
    and asks 2-4 crisp, document-specific clarifying questions before TDD synthesis.
    Falls back cleanly to deterministic `analyze_requirement_gaps_for_discovery()` if LLM fails.
    """
    req = (user_requirement or "").strip()
    if not req or "[Discovery Clarifications]:" in req:
        return None

    lower = req.lower().strip()
    if lower in CONTINUATION_WORDS or any(
        k in lower
        for k in (
            "requested changes for",
            "specifications approved",
            "mock vendor api approved",
            "channel application implementation approved",
            "qa verification approved",
            "security audit approved",
            "proceed with smart",
        )
    ):
        return None

    combined_source = req
    if srs_text and srs_text.strip():
        combined_source = f"{req}\n\n### Attached SRS / BRD Content:\n{srs_text[:150000]}"

    # Skip LLM discovery for very short non-SRS commands unless deterministic loopholes exist
    if len(combined_source) < 60 and not srs_text.strip():
        return analyze_requirement_gaps_for_discovery(req)

    try:
        from src.domain.enums import AgentType
        from src.domain.text_utils import extract_json_object
        from src.infrastructure.llm.provider_resolver import LLMProviderResolver
        from src.ports.llm_gateway import LLMMessage, LLMRequest

        active_resolver: Any = resolver or LLMProviderResolver()
        resolved = active_resolver.resolve_agent_config(
            session=db,
            project_id=project_id,
            agent=AgentType.DOC_REVIEWER,
        )
        system_prompt = (
            "You are a Principal Software Architect conducting a brief Pre-TDD Discovery check before writing a Technical Design Document.\n"
            "Carefully read the user's requirement and any attached SRS/BRD document (regardless of domain: banking cards, fund transfers, e-commerce, healthcare, etc.).\n"
            "Identify 2 to 4 high-impact, document-specific ambiguities, missing lifecycle flows, or scope decisions that should be confirmed with the user BEFORE designing the system.\n"
            "Rules:\n"
            "- Every question MUST reference concrete features/modules from the provided requirement/SRS (never generic boilerplate).\n"
            "- For large BRD/SRS documents (>5,000 chars), ALWAYS confirm Phase 1 module scope, authentication/role expectations, external integration/mocking boundaries, and any missing entity creation or compliance/masking rules.\n"
            "- If the requirement is small, self-contained, and completely unambiguous with no missing endpoints or decisions, return {\"needs_clarification\": false, \"questions\": []}.\n"
            "- Return ONLY valid JSON with schema:\n"
            "{\"needs_clarification\": true, \"questions\": [{\"topic\": \"Short Topic\", \"question\": \"Specific question referencing the SRS/requirement\", \"default_assumption\": \"Smart engineering default if skipped\"}]}"
        )
        req_obj = LLMRequest(
            provider=resolved.provider,
            model=resolved.model,
            fallback_provider=resolved.fallback_provider,
            fallback_model=resolved.fallback_model,
            messages=[
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=combined_source),
            ],
            temperature=0.1,
            max_tokens=1000,
            response_schema={"type": "object"},
        )
        resp = await resolved.adapter.complete(req_obj)
        parsed = extract_json_object(resp.content or "") or {}
        if parsed.get("needs_clarification") is False:
            return analyze_requirement_gaps_for_discovery(req)
        questions = parsed.get("questions") or []
        valid_qs = [
            q for q in questions
            if isinstance(q, dict) and (q.get("question") or "").strip()
        ]
        if valid_qs:
            lines = [
                "#### Requirement Discovery & Clarification",
                "",
                "I reviewed your requirements/SRS. Before Agent 1 designs the Technical Design Document (TDD), please confirm these key points:",
                "",
            ]
            for idx, q in enumerate(valid_qs[:4], 1):
                topic = (q.get("topic") or f"Clarification {idx}").strip()
                question = (q.get("question") or "").strip()
                default_assump = (q.get("default_assumption") or "Proceed with standard production-safe defaults.").strip()
                lines.append(f"**{idx}. {topic}**")
                lines.append(f"- {question}")
                lines.append(f"- *Default if skipped:* {default_assump}")
                lines.append("")
            lines.append("> Reply with your preferences below, or click **Skip & Use Smart Defaults** to proceed immediately.")
            return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001 - LLM discovery falls back to deterministic check
        import logging
        logging.getLogger(__name__).warning(f"LLM pre-TDD discovery skipped, falling back to deterministic check: {exc}")

    return analyze_requirement_gaps_for_discovery(req)


def check_is_answering_discovery(
    db: Session,
    project: ProjectORM | None,
    user_reply: str,
) -> tuple[bool, str]:
    if not project:
        return False, user_reply
    conv = db.query(ConversationORM).filter_by(project_id=project.id).first()
    if not conv:
        return False, user_reply
    recent = (
        db.query(MessageORM)
        .filter_by(conversation_id=conv.id)
        .order_by(MessageORM.created_date.desc())
        .limit(6)
        .all()
    )
    if not recent or recent[0].sender_type != "assistant":
        return False, user_reply
    if "Requirement Discovery & Clarification" not in (recent[0].content or ""):
        return False, user_reply

    base_prompt = ""
    for msg in recent[1:]:
        if msg.sender_type == "user" and (msg.content or "").strip():
            base_prompt = msg.content.strip()
            break
    if not base_prompt:
        return False, user_reply

    cleaned_reply = (user_reply or "").strip() or "Proceed with smart engineering defaults."
    merged = f"{base_prompt}\n\n[Discovery Clarifications]:\n{cleaned_reply}"
    return True, merged


async def classify_conversational_intent(
    user_text: str,
    *,
    has_codebase: bool = False,
    has_tdd: bool = False,
    has_open_defects: bool = False,
    has_attached_files: bool = False,
    target_agent: str | None = None,
    db: Session | None = None,
    project_id: uuid.UUID | None = None,
    resolver: object | None = None,
) -> str:
    """Context-aware router returning 'GREETING', 'CHAT_QA', 'CODE_FIX', or 'BUILD_WORKFLOW'."""
    if has_codebase and has_tdd and is_code_fix_intent(user_text) and not is_qa_explanation_query(user_text):
        return "CODE_FIX"
    base = await classify_user_intent_semantic(
        user_text,
        has_attached_files=has_attached_files,
        db=db,
        project_id=project_id,
        resolver=resolver,
        target_agent=target_agent,
    )
    if base == "GREETING":
        return "GREETING"
    if base == "QA_REVIEW":
        return "CHAT_QA"
    if has_codebase and has_tdd and (has_open_defects or is_code_fix_intent(user_text)) and is_code_fix_intent(user_text):
        return "CODE_FIX"
    return "BUILD_WORKFLOW"


async def classify_user_intent_semantic(
    user_text: str,
    has_attached_files: bool = False,
    db: Session | None = None,
    project_id: uuid.UUID | None = None,
    resolver: object | None = None,
    target_agent: str | None = None,
) -> str:
    """
    Hybrid intent router returning 'GREETING', 'QA_REVIEW', or 'BUILD_WORKFLOW'.
    Uses zero-token shortcuts for greetings and explicit workflow commands, then a
    compact (~120-token) LLM semantic check for natural-language messages (English/Roman Urdu)
    with automatic fallback to deterministic heuristics if the LLM is unavailable.
    """
    text = (user_text or "").strip()
    if not text:
        return "BUILD_WORKFLOW"

    if not has_attached_files and is_conversational_or_greeting(text):
        return "GREETING"

    lower = text.lower().rstrip("!.,? \t\n")
    deterministic_build_markers = (
        "requested changes for",
        "please revise",
        "human revision request",
        "retest",
        "run qa",
        "run security",
        "push channel",
        "push mock",
    )
    if lower in CONTINUATION_WORDS or any(m in lower for m in deterministic_build_markers):
        return "BUILD_WORKFLOW"

    def _heuristic_fallback() -> str:
        is_qa = is_qa_explanation_query(text)
        is_build = is_explicit_build_command(text)
        if is_qa or (has_attached_files and not is_build):
            return "QA_REVIEW"
        return "BUILD_WORKFLOW"

    try:
        from src.domain.enums import AgentType
        from src.infrastructure.llm.provider_resolver import LLMProviderResolver
        from src.ports.llm_gateway import LLMMessage, LLMRequest

        active_resolver: Any = resolver or LLMProviderResolver()
        resolved = active_resolver.resolve_agent_config(
            session=db,
            project_id=project_id,
            agent=AgentType.DOC_REVIEWER,
        )
        system_prompt = (
            "You are the top-level Semantic Intent Router for the Autonomous AI Software Engineer (AAISE) platform.\n"
            "You understand English, Urdu, and Roman Urdu naturally.\n"
            "Classify the user's message into EXACTLY ONE token:\n\n"
            "- QA_REVIEW: The user is ONLY asking a conversational, capability, explanation, or document-review question "
            "(e.g. 'Can you code?', 'What security checks do you perform?', 'How do you test APIs?', "
            "'Is this proposal good to go?', 'Explain section 3', 'Kaun se frameworks support karte ho?') "
            "WITHOUT commanding the agent to write code, generate TDD/specs, patch files, run QA, or run a security scan right now.\n\n"
            "- BUILD_WORKFLOW: The user is giving ANY actionable or imperative request (even short or casual, in English or Roman Urdu) "
            "to write/generate/build/implement code, create TDD/specs, fix/patch a bug, add a feature/field, "
            "run QA tests, or run a security scan "
            "(e.g. 'Write me the code', 'Chalo code kr k dedo', 'Student app bana do', 'Age field add kardo', "
            "'Start working on this', 'Run QA', 'Scan this repo').\n\n"
            "Respond with ONLY one word: QA_REVIEW or BUILD_WORKFLOW."
        )
        mode_label = target_agent if target_agent else "Unified Pipeline (All Agents)"
        user_payload = (
            f"Active Agent Mode: {mode_label}\n"
            f"Has attached file(s): {has_attached_files}\n"
            f"User message: {text[:500]}"
        )
        req = LLMRequest(
            provider=resolved.provider,
            model=resolved.model,
            fallback_provider=resolved.fallback_provider,
            fallback_model=resolved.fallback_model,
            messages=[
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=user_payload),
            ],
            temperature=0.0,
            max_tokens=16,
        )
        resp = await resolved.adapter.complete(req)
        verdict = (resp.content or "").strip().upper()
        if "QA_REVIEW" in verdict:
            return "QA_REVIEW"
        if "BUILD_WORKFLOW" in verdict:
            return "BUILD_WORKFLOW"
    except Exception as exc:  # noqa: BLE001 - semantic router falls back to heuristics
        import logging
        logging.getLogger(__name__).warning(
            f"Semantic intent router failed, falling back to heuristics: {exc}"
        )

    return _heuristic_fallback()
