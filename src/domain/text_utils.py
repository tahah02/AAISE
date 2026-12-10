import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_CODE_SKIP_DIRS = {
    ".git", ".vs", ".idea", "bin", "obj", "node_modules", "__pycache__",
    ".venv", "venv", ".pytest_cache", "TestResults", ".next", "dist", "build",
}
_CODE_EXTENSIONS = {
    ".cs", ".csproj", ".sln", ".py", ".ts", ".tsx", ".js", ".jsx",
    ".json", ".yaml", ".yml", ".rb", ".sql", ".html", ".css",
}


def load_existing_codebase_context(
    repo_path: str,
    max_total_chars: int = 36000,
    max_file_chars: int = 4500,
) -> tuple[list[str], str]:
    root = Path(repo_path)
    if not root.exists():
        return [], ""

    rel_paths: list[str] = []
    file_entries: list[tuple[str, str]] = []
    total_chars = 0

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if any(part in _CODE_SKIP_DIRS or part.startswith(".") for part in rel_parts):
            continue
        name_lower = p.name.lower()
        if name_lower in ("readme.md", "package-lock.json", "pnpm-lock.yaml") or ".db" in name_lower:
            continue
        if name_lower.endswith((".deps.json", ".runtimeconfig.json", ".g.cs", ".assemblyinfo.cs")):
            continue
        if p.suffix.lower() not in _CODE_EXTENSIONS:
            continue

        rel_posix = "/".join(rel_parts)
        rel_paths.append(rel_posix)
        if total_chars >= max_total_chars:
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if len(content) > max_file_chars:
            content = content[:max_file_chars] + "\n... [truncated]"
        if total_chars + len(content) > max_total_chars:
            remaining = max_total_chars - total_chars
            if remaining > 400:
                content = content[:remaining] + "\n... [truncated]"
            else:
                continue
        file_entries.append((rel_posix, content))
        total_chars += len(content)

    if not rel_paths:
        return [], ""

    tree_block = "\n".join(f"- {rp}" for rp in rel_paths)
    files_block = "\n\n".join(f"### Existing `{rp}`:\n```\n{body}\n```" for rp, body in file_entries)
    snapshot = f"### Existing File Tree ({len(rel_paths)} files):\n{tree_block}\n\n{files_block}"
    return rel_paths, snapshot


def build_surgical_patch_section(
    repo_label: str,
    existing_paths: list[str],
    snapshot: str,
) -> str:
    return (
        f"## EXISTING CODEBASE ON DISK (`{repo_label}/`) — SURGICAL INCREMENTAL PATCH MODE:\n"
        f"This repository ALREADY contains working source code ({len(existing_paths)} files). "
        f"You MUST act like a senior engineer making targeted, surgical edits:\n"
        f"1. Carefully inspect the existing codebase below and determine ONLY the files that must be modified or newly created to satisfy the latest requirement / change request / bug fix.\n"
        f"2. Return in your JSON `files` dictionary ONLY the modified or newly created files (with each returned file's complete updated content). DO NOT return or rewrite unchanged files.\n"
        f"3. Preserve all existing namespaces, DI registrations, working endpoints, and untouched files verbatim.\n"
        f"4. Use exact existing relative file paths (e.g. `Models/Student.cs`, `DTOs/CreateStudentRequest.cs`).\n\n"
        f"{snapshot}"
    )


def clean_markdown_fence(text: str) -> str:
    s = (text or "").strip()
    prefixes = ("```markdown", "```md", "```json", "```python", "```csharp", "```cs", "```ts", "```")
    for prefix in prefixes:
        if s.startswith(prefix):
            s = s[len(prefix) :]
            break
    if s.endswith("```"):
        s = s[:-3]
    return s.strip()


def extract_json_object(raw_content: str) -> dict[str, Any] | None:
    if not raw_content:
        return None

    cleaned = clean_markdown_fence(raw_content)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_content, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    start = raw_content.find("{")
    end = raw_content.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(raw_content[start : end + 1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    return None
