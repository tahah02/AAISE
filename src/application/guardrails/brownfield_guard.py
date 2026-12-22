import json
import os
import re
from pathlib import Path
from typing import Any

from src.application.guardrails.output_guardrail import OutputSafetyError

_DESTRUCTIVE_DDL_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("DESTRUCTIVE_DROP_TABLE", re.compile(r"\bdrop\s+table\b", re.IGNORECASE), "drop table"),
    ("DESTRUCTIVE_DROP_COLUMN", re.compile(r"\bdrop\s+column\b", re.IGNORECASE), "drop column"),
    ("DESTRUCTIVE_TRUNCATE_TABLE", re.compile(r"\btruncate\s+table\b", re.IGNORECASE), "truncate table"),
    ("DESTRUCTIVE_OP_DROP_TABLE", re.compile(r"\bop\.drop_table\s*\(", re.IGNORECASE), "drop table"),
    ("DESTRUCTIVE_OP_DROP_COLUMN", re.compile(r"\bop\.drop_column\s*\(", re.IGNORECASE), "drop column"),
    ("DESTRUCTIVE_EF_DROP_TABLE", re.compile(r"\bmigrationBuilder\.DropTable\s*\(", re.IGNORECASE), "drop table"),
    ("DESTRUCTIVE_EF_DROP_COLUMN", re.compile(r"\bmigrationBuilder\.DropColumn\s*\(", re.IGNORECASE), "drop column"),
)

_MIGRATION_PATH_RE = re.compile(r"(?:^|/)(?:alembic/versions|migrations)/[^/]+$", re.IGNORECASE)
_CODE_DDL_EXTS = frozenset({".py", ".cs", ".sql", ".ts", ".js"})


def _norm(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _parse_requirements_packages(content: str) -> set[str]:
    pkgs: set[str] = set()
    for line in (content or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "-")):
            continue
        name = re.split(r"[=<>!~;\[\s]", stripped, maxsplit=1)[0].strip().lower()
        if name:
            pkgs.add(name)
    return pkgs


def _parse_package_json_deps(content: str) -> set[str]:
    try:
        data = json.loads(content or "{}")
    except (json.JSONDecodeError, TypeError, ValueError):
        return set()
    deps: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        sec = data.get(section)
        if isinstance(sec, dict):
            deps.update(str(k).strip().lower() for k in sec)
    return deps


def _parse_csproj_packages(content: str) -> set[str]:
    return {
        m.group(1).strip().lower()
        for m in re.finditer(r'PackageReference\s+Include="([^"]+)"', content or "", re.IGNORECASE)
    }


def extract_codebase_dna(repo_path: str | Path, existing_paths: list[str]) -> str:
    if not existing_paths:
        return ""

    norm_paths = [_norm(p) for p in existing_paths]
    top_dirs = sorted({p.split("/")[0] for p in norm_paths if "/" in p})
    exts = sorted({Path(p).suffix.lower() for p in norm_paths if Path(p).suffix})

    snake_count = sum(1 for p in norm_paths if "_" in Path(p).stem and Path(p).stem.islower())
    pascal_count = sum(1 for p in norm_paths if Path(p).stem[:1].isupper() and "_" not in Path(p).stem)
    if pascal_count > snake_count:
        naming_style = "PascalCase filenames (C# / .NET / React component convention)"
    elif snake_count > 0:
        naming_style = "snake_case filenames (Python convention)"
    else:
        naming_style = "Mixed / framework-standard filenames"

    has_migrations = any(_MIGRATION_PATH_RE.search(p) for p in norm_paths)
    has_tests = any("test" in p.lower() for p in norm_paths)

    lines = [
        "## Existing Codebase DNA & Brownfield Guardrails:",
        f"- **Directory Structure**: {', '.join(top_dirs[:12]) if top_dirs else 'Flat root layout'}",
        f"- **File Types**: {', '.join(exts[:10]) if exts else 'Unknown'}",
        f"- **Naming Convention**: {naming_style}",
        f"- **Existing Migrations Present**: {'Yes (DO NOT edit or delete existing migration files; only add additive migrations)' if has_migrations else 'No'}",
        f"- **Existing Test Suite Present**: {'Yes (preserve existing tests and follow the same test runner style)' if has_tests else 'No'}",
        "- **Strict Brownfield Rules**:",
        "  1. Match the existing codebase's architecture, naming style, and ORM/framework conventions.",
        "  2. Do NOT introduce unrequested third-party libraries or new architectural patterns.",
        "  3. Do NOT emit destructive DDL (`DROP TABLE`, `DROP COLUMN`, `TRUNCATE`) unless explicitly approved.",
        "  4. Restrict edits strictly to files required for the requested change (no unrelated refactoring).",
    ]
    return "\n".join(lines)


class BrownfieldGuard:
    @staticmethod
    def get_max_patch_ratio() -> float:
        try:
            return float(os.getenv("AAISE_MAX_PATCH_FILE_RATIO", "0.60"))
        except ValueError:
            return 0.60

    @staticmethod
    def enforce_brownfield_patch(
        repo_path: str | Path,
        proposed_files: dict[str, str],
        existing_paths: list[str],
        user_context: str = "",
        allow_full_rewrite: bool = False,
        max_patch_ratio: float | None = None,
    ) -> dict[str, Any]:
        if not proposed_files or not existing_paths:
            return {"allowed": True, "warnings": []}

        root = Path(repo_path)
        existing_norm = {_norm(p).lower(): _norm(p) for p in existing_paths}
        ctx_lower = (user_context or "").lower()
        warnings: list[str] = []

        # 1. DB & Migration Safety Guard
        for raw_path, content in proposed_files.items():
            norm_p = _norm(raw_path)
            if _MIGRATION_PATH_RE.search(norm_p) and norm_p.lower() in existing_norm:
                raise OutputSafetyError(
                    f"Brownfield migration guard blocked modification of existing migration file '{norm_p}'. "
                    "Create a new additive migration instead of editing historical migrations.",
                    file_path=norm_p,
                    matched_rule="EXISTING_MIGRATION_MODIFIED",
                )

            if Path(norm_p).suffix.lower() in _CODE_DDL_EXTS:
                # Ignore downgrade() bodies in Alembic migrations when checking destructive DDL
                check_text = content.split("def downgrade")[0] if "def downgrade" in content else content
                for rule_name, rx, allow_phrase in _DESTRUCTIVE_DDL_RULES:
                    if rx.search(check_text) and allow_phrase not in ctx_lower:
                        raise OutputSafetyError(
                            f"Brownfield DB guard blocked destructive schema operation ({rule_name}) in '{norm_p}' "
                            "without explicit user approval.",
                            file_path=norm_p,
                            matched_rule=rule_name,
                        )

        # 2. Dependency / New Pattern Lock Guard
        for raw_path, content in proposed_files.items():
            norm_p = _norm(raw_path)
            fname = Path(norm_p).name.lower()
            disk_file = root / norm_p
            if not disk_file.exists():
                continue

            try:
                old_text = disk_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            old_pkgs: set[str] = set()
            new_pkgs: set[str] = set()
            if fname == "requirements.txt":
                old_pkgs = _parse_requirements_packages(old_text)
                new_pkgs = _parse_requirements_packages(content)
            elif fname == "package.json":
                old_pkgs = _parse_package_json_deps(old_text)
                new_pkgs = _parse_package_json_deps(content)
            elif fname.endswith(".csproj"):
                old_pkgs = _parse_csproj_packages(old_text)
                new_pkgs = _parse_csproj_packages(content)
            else:
                continue

            added_pkgs = sorted(p for p in (new_pkgs - old_pkgs) if p not in ctx_lower)
            if added_pkgs:
                raise OutputSafetyError(
                    f"Brownfield dependency lock blocked unrequested new package(s) in '{norm_p}': {', '.join(added_pkgs)}. "
                    "Mention the package explicitly in the requirements/TDD to authorize adding it.",
                    file_path=norm_p,
                    matched_rule="UNREQUESTED_DEPENDENCY_ADDED",
                )

        # 3. Refactoring Blast-Radius Cap
        explicit_rewrite = allow_full_rewrite or any(
            kw in ctx_lower for kw in ("full rewrite", "rewrite all", "refactor all", "rebuild from scratch")
        )
        ratio_cap = max_patch_ratio if max_patch_ratio is not None else BrownfieldGuard.get_max_patch_ratio()
        if not explicit_rewrite and len(existing_norm) >= 4 and 0.0 < ratio_cap < 1.0:
            touched_existing = [
                _norm(p) for p in proposed_files if _norm(p).lower() in existing_norm
            ]
            ratio = len(touched_existing) / len(existing_norm)
            if ratio > ratio_cap:
                raise OutputSafetyError(
                    f"Brownfield refactoring guard blocked oversized patch touching {len(touched_existing)}/{len(existing_norm)} "
                    f"existing files ({int(ratio * 100)}% > {int(ratio_cap * 100)}% cap). "
                    "Scope changes strictly to affected files or explicitly authorize a full rewrite.",
                    matched_rule="BLAST_RADIUS_EXCEEDED",
                )

        return {"allowed": True, "warnings": warnings}
