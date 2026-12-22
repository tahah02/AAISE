import os
import re
from pathlib import Path
from typing import Any

_SKIP_DIRS = frozenset({".git", "bin", "obj", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build"})
_HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


_SAMPLE_ID_SEG_RE = re.compile(
    r"^(?:"
    r":[A-Za-z_][A-Za-z0-9_]*"
    r"|\{[^}]+\}"
    r"|<[^>]+>"
    r"|\d+"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|(?![vV]\d+$)(?=.*\d)[A-Za-z0-9_-]{3,}"
    r")$"
)


def normalize_route(path: str) -> str:
    clean = (path or "").strip().split("?", 1)[0].strip()
    if not clean:
        return "/"
    segments = [seg for seg in clean.split("/") if seg]
    norm_segments = [
        "{param}" if _SAMPLE_ID_SEG_RE.match(seg) else seg.lower()
        for seg in segments
    ]
    return "/" + "/".join(norm_segments) if norm_segments else "/"


def extract_tdd_routes(tdd_text: str) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    if not tdd_text:
        return routes

    # Matches: GET /api/v1/orders, `POST /api/v1/orders`, | GET | `/api/v1/orders` |
    direct_re = re.compile(
        r"\b(GET|POST|PUT|PATCH|DELETE)\b[\s`|]+(`?/[a-zA-Z0-9_\-./{}:<>?=&]+`?)",
        re.IGNORECASE,
    )
    for m in direct_re.finditer(tdd_text):
        method = m.group(1).upper()
        raw_path = m.group(2).strip("`.,;)")
        if raw_path.startswith("/") and not raw_path.startswith("//"):
            routes.add((method, normalize_route(raw_path)))
    return routes


def _extract_python_routes(text: str) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    prefix_match = re.search(r'APIRouter\([^)]*prefix\s*=\s*["\']([^"\']+)["\']', text)
    prefix = prefix_match.group(1).rstrip("/") if prefix_match else ""

    for m in re.finditer(
        r'@(?:router|app)\.(get|post|put|patch|delete)\(\s*["\']([^"\']*)["\']',
        text,
        re.IGNORECASE,
    ):
        method = m.group(1).upper()
        sub = m.group(2)
        full = f"{prefix}/{sub.lstrip('/')}" if prefix and sub else (prefix or sub or "/")
        routes.add((method, normalize_route(full)))
    return routes


def _extract_csharp_routes(text: str) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    ctrl_match = re.search(r"class\s+([A-Za-z0-9_]+?)Controller\b", text)
    ctrl_name = ctrl_match.group(1).lower() if ctrl_match else ""

    route_attr = re.search(r'\[Route\(\s*"([^"]+)"\s*\)\]', text)
    base_route = ""
    if route_attr:
        base_route = route_attr.group(1).replace("[controller]", ctrl_name).strip("/")

    for m in re.finditer(
        r'\[Http(Get|Post|Put|Patch|Delete)(?:\(\s*"([^"]*)"\s*\))?\]',
        text,
        re.IGNORECASE,
    ):
        method = m.group(1).upper()
        sub = (m.group(2) or "").strip()
        if sub.startswith("/"):
            full = sub
        elif base_route and sub:
            full = f"/{base_route}/{sub.lstrip('/')}"
        elif base_route:
            full = f"/{base_route}"
        else:
            full = f"/{sub}"
        routes.add((method, normalize_route(full)))

    for m in re.finditer(
        r'\.Map(Get|Post|Put|Patch|Delete)\(\s*"([^"]+)"',
        text,
        re.IGNORECASE,
    ):
        routes.add((m.group(1).upper(), normalize_route(m.group(2))))

    return routes


def extract_repo_routes(repo_dir: Path) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    if not repo_dir.exists() or not repo_dir.is_dir():
        return routes

    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for fname in files:
            fpath = Path(root) / fname
            ext = fpath.suffix.lower()
            if ext not in (".py", ".cs", ".ts", ".tsx", ".js"):
                continue
            if "test" in fpath.stem.lower() or "tests" in {p.lower() for p in fpath.parts}:
                continue
            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            if ext == ".py":
                routes.update(_extract_python_routes(content))
            elif ext == ".cs":
                routes.update(_extract_csharp_routes(content))
            elif fname in ("route.ts", "route.tsx", "route.js") and "api" in {p.lower() for p in fpath.parts}:
                rel_parts = list(fpath.parent.relative_to(repo_dir).parts)
                if "app" in rel_parts:
                    rel_parts = rel_parts[rel_parts.index("app") + 1 :]
                api_path = "/" + "/".join(re.sub(r"\[([^\]]+)\]", "{param}", p) for p in rel_parts)
                for method in _HTTP_METHODS:
                    if re.search(rf"export\s+(?:async\s+)?function\s+{method}\b", content):
                        routes.add((method, normalize_route(api_path)))
    return routes


def audit_code_against_tdd(workspace_path: str | Path) -> dict[str, Any]:
    ws = Path(workspace_path)
    tdd_path = ws / "docs" / "TECHNICAL_DESIGN.md"
    if not tdd_path.exists():
        return {
            "status": "SKIPPED",
            "score": 100,
            "repos_audited": [],
            "expected_count": 0,
            "matched_routes": [],
            "missing_routes": [],
            "extra_routes": [],
            "markdown_summary": "",
        }

    tdd_text = tdd_path.read_text(encoding="utf-8", errors="ignore")
    expected_routes = extract_tdd_routes(tdd_text)
    if not expected_routes:
        return {
            "status": "SKIPPED",
            "score": 100,
            "repos_audited": [],
            "expected_count": 0,
            "matched_routes": [],
            "missing_routes": [],
            "extra_routes": [],
            "markdown_summary": "",
        }

    repos_audited: list[str] = []
    implemented_routes: set[tuple[str, str]] = set()
    for repo_name in ("channel-app", "mock-vendor-api"):
        rdir = ws / repo_name
        if rdir.exists() and rdir.is_dir():
            repos_audited.append(repo_name)
            implemented_routes.update(extract_repo_routes(rdir))

    matched = sorted(expected_routes & implemented_routes)
    missing = sorted(expected_routes - implemented_routes)
    # Ignore standard /health endpoints as harmless operational additions
    extra = sorted(
        r for r in (implemented_routes - expected_routes) if r[1] not in ("/health", "/api/health", "/api/v1/health")
    )

    coverage_ratio = len(matched) / len(expected_routes) if expected_routes else 1.0
    penalty = min(25, len(extra) * 5)
    score = max(0, min(100, round(coverage_ratio * 100) - penalty))
    status = "PASSED" if (not missing and not extra) else "DRIFT_DETECTED"

    def _fmt(items: list[tuple[str, str]]) -> list[str]:
        return [f"{m} {p}" for m, p in items]

    md_lines = [
        "",
        "#### Red Team 3: Business Logic & Scope Diff Audit",
        f"- **Audit Status**: `{status}` (`{score}/100`) | **Repos Audited**: {', '.join(f'`{r}`' for r in repos_audited) or '`none`'}",
        f"- **TDD Route Coverage**: `{len(matched)}/{len(expected_routes)}` matched",
    ]
    if missing:
        md_lines.append(f"- **Missing TDD Routes**: {', '.join(f'`{x}`' for x in _fmt(missing)[:8])}")
    if extra:
        md_lines.append(f"- **Out-of-Scope Extra Routes**: {', '.join(f'`{x}`' for x in _fmt(extra)[:8])}")

    return {
        "status": status,
        "score": score,
        "repos_audited": repos_audited,
        "expected_count": len(expected_routes),
        "matched_routes": _fmt(matched),
        "missing_routes": _fmt(missing),
        "extra_routes": _fmt(extra),
        "markdown_summary": "\n".join(md_lines),
    }
