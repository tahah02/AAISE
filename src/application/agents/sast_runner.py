import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_SEVERITY_RANK: dict[str, int] = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
    "INFO": 0,
}

_SAFE_ENV_KEYS = frozenset({
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
})

_CWE_RE = re.compile(r"CWE-\d+", re.IGNORECASE)


def _build_scrubbed_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in _SAFE_ENV_KEYS}
    env["PYTHONUTF8"] = "1"
    env["SEMGREP_SEND_METRICS"] = "off"
    return env


def _normalize_cwe(raw: Any) -> str:
    if isinstance(raw, int):
        return f"CWE-{raw}"
    if isinstance(raw, list) and raw:
        for item in raw:
            norm = _normalize_cwe(item)
            if norm:
                return norm
        return ""
    if isinstance(raw, dict):
        if "id" in raw:
            return _normalize_cwe(raw["id"])
        return ""
    if isinstance(raw, str):
        m = _CWE_RE.search(raw)
        if m:
            return m.group(0).upper()
        if raw.strip().isdigit():
            return f"CWE-{raw.strip()}"
    return ""


def _normalize_rel_path(raw_path: str, repo_root: Path, prefix: str = "") -> str:
    try:
        p = Path(raw_path)
        if p.is_absolute():
            rel = p.resolve().relative_to(repo_root.resolve()).as_posix()
        else:
            rel = raw_path.replace("\\", "/").lstrip("./")
    except ValueError:
        rel = raw_path.replace("\\", "/").lstrip("./")
    return f"{prefix}{rel}" if prefix and not rel.startswith(prefix) else rel


def _map_semgrep_severity(raw: str) -> str:
    s = (raw or "").strip().upper()
    if s in ("CRITICAL", "ERROR"):
        return "HIGH"
    if s in ("WARNING", "MEDIUM"):
        return "MEDIUM"
    if s in ("INFO", "LOW"):
        return "LOW"
    return "MEDIUM"


def _map_bandit_severity(raw: str) -> str:
    s = (raw or "").strip().upper()
    if s in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        return s
    return "MEDIUM"


@dataclass
class SASTToolRunResult:
    findings: list[dict[str, Any]] = field(default_factory=list)
    tool_status: list[dict[str, Any]] = field(default_factory=list)
    active_tools: list[str] = field(default_factory=list)


class DeterministicSASTRunner:
    def __init__(self, *, timeout_seconds: float = 60.0) -> None:
        self.timeout_seconds = max(5.0, float(timeout_seconds))

    @staticmethod
    def parse_bandit_json(
        raw_json: str,
        *,
        repo_root: Path,
        target_repo: str = "CHANNEL_APP",
        prefix: str = "",
    ) -> list[dict[str, Any]]:
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return []
        results = payload.get("results")
        if not isinstance(results, list):
            return []

        findings: list[dict[str, Any]] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            rule_id = str(item.get("test_id") or item.get("test_name") or "BANDIT_RULE").strip()
            cwe = _normalize_cwe(item.get("issue_cwe")) or "CWE-000"
            rel_path = _normalize_rel_path(str(item.get("filename") or "unknown"), repo_root, prefix=prefix)
            line_num = item.get("line_number")
            line_int = int(line_num) if isinstance(line_num, int) else None
            severity = _map_bandit_severity(str(item.get("issue_severity") or "MEDIUM"))
            test_name = str(item.get("test_name") or rule_id).upper()
            desc = str(item.get("issue_text") or f"Bandit {rule_id} finding detected.")
            more_info = str(item.get("more_info") or "").strip()
            remediation = f"Remediate Bandit {rule_id} ({cwe})." + (f" Reference: {more_info}" if more_info else "")
            findings.append(
                {
                    "severity": severity,
                    "vulnerability_type": test_name,
                    "cwe": cwe,
                    "rule_id": f"bandit:{rule_id}",
                    "target_repo": target_repo,
                    "file_path": rel_path,
                    "line_number": line_int,
                    "description": desc,
                    "scanned_snippet": str(item.get("code") or "")[:300],
                    "remediation_advice": remediation,
                    "source": "tool:bandit",
                    "sources": ["tool:bandit"],
                }
            )
        return findings

    @staticmethod
    def parse_semgrep_json(
        raw_json: str,
        *,
        repo_root: Path,
        target_repo: str = "CHANNEL_APP",
        prefix: str = "",
    ) -> list[dict[str, Any]]:
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return []
        results = payload.get("results")
        if not isinstance(results, list):
            return []

        findings: list[dict[str, Any]] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            check_id = str(item.get("check_id") or "semgrep.rule").strip()
            raw_extra = item.get("extra")
            extra: dict[str, Any] = raw_extra if isinstance(raw_extra, dict) else {}
            raw_meta = extra.get("metadata")
            meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
            cwe = _normalize_cwe(meta.get("cwe")) or "CWE-000"
            rel_path = _normalize_rel_path(str(item.get("path") or "unknown"), repo_root, prefix=prefix)
            raw_start = item.get("start")
            start: dict[str, Any] = raw_start if isinstance(raw_start, dict) else {}
            line_num = start.get("line")
            line_int = int(line_num) if isinstance(line_num, int) else None
            severity = _map_semgrep_severity(str(extra.get("severity") or meta.get("impact") or "WARNING"))
            if str(meta.get("impact") or "").upper() == "HIGH" and str(meta.get("confidence") or "").upper() == "HIGH":
                severity = "CRITICAL"
            message = str(extra.get("message") or f"Semgrep rule {check_id} matched.")
            vuln_type = str(meta.get("vulnerability_class", [check_id])[0] if isinstance(meta.get("vulnerability_class"), list) and meta.get("vulnerability_class") else check_id).upper()
            fix_hint = str(extra.get("fix") or "").strip()
            remediation = (
                f"Apply fix for {check_id} ({cwe}): {fix_hint[:200]}"
                if fix_hint
                else f"Remediate Semgrep finding {check_id} ({cwe}) per OWASP guidance."
            )
            findings.append(
                {
                    "severity": severity,
                    "vulnerability_type": vuln_type[:100],
                    "cwe": cwe,
                    "rule_id": f"semgrep:{check_id}",
                    "target_repo": target_repo,
                    "file_path": rel_path,
                    "line_number": line_int,
                    "description": message,
                    "scanned_snippet": str(extra.get("lines") or "")[:300],
                    "remediation_advice": remediation,
                    "source": "tool:semgrep",
                    "sources": ["tool:semgrep"],
                }
            )
        return findings

    def _run_tool_command(self, cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            shell=False,
            env=_build_scrubbed_env(),
            timeout=self.timeout_seconds,
            check=False,
        )

    def scan_directory(
        self,
        repo_path: str | Path,
        *,
        target_repo: str = "CHANNEL_APP",
        prefix: str = "",
    ) -> SASTToolRunResult:
        result = SASTToolRunResult()
        root = Path(repo_path)
        if not root.exists() or not root.is_dir():
            return result

        has_python = any(root.rglob("*.py"))

        semgrep_bin = shutil.which("semgrep")
        if semgrep_bin:
            try:
                proc = self._run_tool_command(
                    [semgrep_bin, "scan", "--json", "--config", "auto", "--no-git-ignore", "--quiet", str(root)],
                    cwd=root,
                )
                if proc.stdout and proc.stdout.strip().startswith("{"):
                    parsed = self.parse_semgrep_json(proc.stdout, repo_root=root, target_repo=target_repo, prefix=prefix)
                    result.findings.extend(parsed)
                    result.active_tools.append("semgrep")
                    result.tool_status.append({"tool": "semgrep", "status": "EXECUTED", "findings": len(parsed)})
                else:
                    result.tool_status.append({
                        "tool": "semgrep",
                        "status": "ERROR",
                        "reason": (proc.stderr or f"exit={proc.returncode}")[:200],
                    })
            except (subprocess.TimeoutExpired, OSError) as exc:
                result.tool_status.append({"tool": "semgrep", "status": "ERROR", "reason": str(exc)[:200]})
        else:
            result.tool_status.append({
                "tool": "semgrep",
                "status": "UNAVAILABLE",
                "reason": "semgrep binary not installed on PATH",
            })

        if has_python:
            bandit_bin = shutil.which("bandit")
            if bandit_bin:
                try:
                    proc = self._run_tool_command(
                        [bandit_bin, "-r", str(root), "-f", "json", "-q"],
                        cwd=root,
                    )
                    if proc.stdout and proc.stdout.strip().startswith("{"):
                        parsed = self.parse_bandit_json(proc.stdout, repo_root=root, target_repo=target_repo, prefix=prefix)
                        result.findings.extend(parsed)
                        result.active_tools.append("bandit")
                        result.tool_status.append({"tool": "bandit", "status": "EXECUTED", "findings": len(parsed)})
                    else:
                        result.tool_status.append({
                            "tool": "bandit",
                            "status": "ERROR",
                            "reason": (proc.stderr or f"exit={proc.returncode}")[:200],
                        })
                except (subprocess.TimeoutExpired, OSError) as exc:
                    result.tool_status.append({"tool": "bandit", "status": "ERROR", "reason": str(exc)[:200]})
            else:
                result.tool_status.append({
                    "tool": "bandit",
                    "status": "UNAVAILABLE",
                    "reason": "bandit binary not installed on PATH",
                })

        return result


def _finding_dedup_key(f: dict[str, Any]) -> tuple[str, int | None, str, str]:
    fp = str(f.get("file_path") or "").replace("\\", "/").lstrip("./").lower()
    raw_ln = f.get("line_number")
    ln = int(raw_ln) if isinstance(raw_ln, int) else None
    cwe = _normalize_cwe(f.get("cwe") or f.get("cwe_id")) or "CWE-000"
    rule_id = str(f.get("rule_id") or f.get("id") or f.get("vulnerability_type") or "").strip().lower()
    return (fp, ln, cwe, rule_id)


def merge_and_deduplicate_findings(
    tool_findings: list[dict[str, Any]],
    llm_findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_exact_key: dict[tuple[str, int | None, str, str], dict[str, Any]] = {}
    by_loc_cwe: dict[tuple[str, int | None, str], tuple[str, int | None, str, str]] = {}
    by_file_cat: dict[tuple[str, str], tuple[str, int | None, str, str]] = {}

    def _norm_cat(entry: dict[str, Any]) -> str:
        cat = str(entry.get("category") or entry.get("vulnerability_type") or "").strip().upper()
        if cat == "HARDCODED_SECRET":
            return "HARDCODED_SECRETS"
        return cat

    def _merge_into(existing: dict[str, Any], incoming: dict[str, Any], incoming_source: str) -> None:
        ex_sev = str(existing.get("severity") or "LOW").upper()
        in_sev = str(incoming.get("severity") or "LOW").upper()
        if _SEVERITY_RANK.get(in_sev, 0) > _SEVERITY_RANK.get(ex_sev, 0):
            existing["severity"] = in_sev
        ex_sources = list(existing.get("sources") or ([existing["source"]] if existing.get("source") else []))
        in_sources = list(incoming.get("sources") or [incoming_source])
        for src in in_sources:
            if src not in ex_sources:
                ex_sources.append(src)
        existing["sources"] = ex_sources
        if len(str(incoming.get("remediation_advice") or "")) > len(str(existing.get("remediation_advice") or "")):
            existing["remediation_advice"] = incoming["remediation_advice"]

    for f in tool_findings:
        entry = dict(f)
        entry.setdefault("source", "tool:deterministic")
        entry.setdefault("sources", [entry["source"]])
        key = _finding_dedup_key(entry)
        if key in by_exact_key:
            _merge_into(by_exact_key[key], entry, entry["source"])
        else:
            by_exact_key[key] = entry
            loc_cwe = (key[0], key[1], key[2])
            if key[2] != "CWE-000" and key[1] is not None and loc_cwe not in by_loc_cwe:
                by_loc_cwe[loc_cwe] = key
            fc = (key[0], _norm_cat(entry))
            if fc[1] and fc not in by_file_cat:
                by_file_cat[fc] = key

    for f in llm_findings:
        entry = dict(f)
        entry.setdefault("source", "llm")
        entry.setdefault("sources", ["llm"])
        key = _finding_dedup_key(entry)
        if key in by_exact_key:
            _merge_into(by_exact_key[key], entry, "llm")
            continue
        loc_cwe = (key[0], key[1], key[2])
        has_explicit_rule = bool(entry.get("rule_id"))
        if not has_explicit_rule and key[2] != "CWE-000" and key[1] is not None and loc_cwe in by_loc_cwe:
            _merge_into(by_exact_key[by_loc_cwe[loc_cwe]], entry, "llm")
            continue
        fc = (key[0], _norm_cat(entry))
        if not has_explicit_rule and fc[1] and fc in by_file_cat:
            _merge_into(by_exact_key[by_file_cat[fc]], entry, "llm")
            continue
        by_exact_key[key] = entry

    return list(by_exact_key.values())
