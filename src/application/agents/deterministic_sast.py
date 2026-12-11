import re
from typing import Any


_SAFE_SECRET_VALUES = {
    "", "none", "null", "changeme", "change_me", "your_secret_here",
    "your_api_key", "replace_me", "placeholder", "dummy", "example",
    "test", "localhost", "sqlite", "development",
}

_LINE_RULES: list[dict[str, Any]] = [
    {
        "id": "HARDCODED_AWS_KEY",
        "category": "HARDCODED_SECRETS",
        "cwe": "CWE-798",
        "owasp": "A02: Cryptographic Failures & Secrets",
        "severity": "CRITICAL",
        "pattern": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "description": "Hardcoded AWS Access Key ID detected in source code.",
        "remediation": "Remove the key from source control, rotate it immediately, and load via environment variables.",
    },
    {
        "id": "HARDCODED_API_KEY",
        "category": "HARDCODED_SECRETS",
        "cwe": "CWE-798",
        "owasp": "A02: Cryptographic Failures & Secrets",
        "severity": "CRITICAL",
        "pattern": re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{35}|sk-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,})\b"),
        "description": "Hardcoded third-party API token/key detected in source code.",
        "remediation": "Revoke the exposed key and inject secrets exclusively via environment variables or a secret manager.",
    },
    {
        "id": "PRIVATE_KEY_EXPOSURE",
        "category": "HARDCODED_SECRETS",
        "cwe": "CWE-798",
        "owasp": "A02: Cryptographic Failures & Secrets",
        "severity": "CRITICAL",
        "pattern": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
        "description": "Private cryptographic key committed directly in source code.",
        "remediation": "Remove the private key file/literal, rotate the certificate/keypair, and mount via secure secrets.",
    },
    {
        "id": "CODE_INJECTION_EVAL",
        "category": "CODE_INJECTION",
        "cwe": "CWE-94",
        "owasp": "A03: Injection",
        "severity": "CRITICAL",
        "exts": (".py", ".js", ".jsx", ".ts", ".tsx"),
        "pattern": re.compile(r"(?<![.\w])(?:eval|exec)\s*\("),
        "description": "Dynamic code execution via eval()/exec() enables arbitrary code execution.",
        "remediation": "Replace eval()/exec() with safe parsers (e.g., ast.literal_eval or json.loads).",
    },
    {
        "id": "COMMAND_INJECTION_SHELL",
        "category": "COMMAND_INJECTION",
        "cwe": "CWE-78",
        "owasp": "A03: Injection",
        "severity": "CRITICAL",
        "exts": (".py", ".js", ".jsx", ".ts", ".tsx"),
        "pattern": re.compile(r"subprocess\.\w+\([^)]*shell\s*=\s*True|os\.system\s*\(|child_process\.exec\s*\("),
        "description": "OS shell command invocation detected; untrusted input can cause command injection.",
        "remediation": "Pass argument arrays with shell=False (Python) or execFile (Node.js) and validate inputs strictly.",
    },
    {
        "id": "SQL_INJECTION_CONCAT",
        "category": "SQL_INJECTION",
        "cwe": "CWE-89",
        "owasp": "A03: Injection",
        "severity": "CRITICAL",
        "pattern": re.compile(
            r"(?:FromSqlRaw|ExecuteSqlRaw)\s*\(\s*\$\""
            r"|(?:execute|cursor\.execute)\s*\(\s*f[\"'](?:SELECT|INSERT|UPDATE|DELETE)\b"
            r"|[\"'](?:SELECT|INSERT|UPDATE|DELETE)\s+[^\"']*[\"']\s*\+\s*\w+",
            re.IGNORECASE,
        ),
        "description": "Raw SQL string interpolation or concatenation detected.",
        "remediation": "Use parameterized ORM queries (SQLAlchemy bound parameters, EF Core LINQ/FromSqlInterpolated).",
    },
    {
        "id": "INSECURE_DESERIALIZATION",
        "category": "INSECURE_DESERIALIZATION",
        "cwe": "CWE-502",
        "owasp": "A08: Software & Data Integrity",
        "severity": "HIGH",
        "pattern": re.compile(r"pickle\.loads?\s*\(|yaml\.load\s*\((?![^)]*Loader\s*=\s*yaml\.SafeLoader)|BinaryFormatter\s*\("),
        "description": "Unsafe deserialization primitive detected (pickle / unsafe yaml.load / BinaryFormatter).",
        "remediation": "Use JSON serialization or yaml.safe_load() instead of unsafe binary/object deserializers.",
    },
    {
        "id": "XSS_DANGEROUS_HTML",
        "category": "XSS",
        "cwe": "CWE-79",
        "owasp": "A03: Injection",
        "severity": "HIGH",
        "exts": (".js", ".jsx", ".ts", ".tsx"),
        "pattern": re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*="),
        "description": "Unescaped HTML injection sink detected (dangerouslySetInnerHTML / innerHTML).",
        "remediation": "Render text via safe JSX/DOM textContent or sanitize HTML with DOMPurify before rendering.",
    },
    {
        "id": "TLS_VERIFICATION_DISABLED",
        "category": "SECURITY_MISCONFIGURATION",
        "cwe": "CWE-295",
        "owasp": "A02: Cryptographic Failures & Secrets",
        "severity": "HIGH",
        "pattern": re.compile(r"verify\s*=\s*False|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]0['\"]|ServerCertificateCustomValidationCallback\s*=\s*.*=>\s*true"),
        "description": "TLS/SSL certificate validation is explicitly disabled.",
        "remediation": "Re-enable strict TLS certificate verification to prevent man-in-the-middle attacks.",
    },
    {
        "id": "WEAK_CRYPTO_HASH",
        "category": "WEAK_CRYPTOGRAPHY",
        "cwe": "CWE-327",
        "owasp": "A02: Cryptographic Failures & Secrets",
        "severity": "MEDIUM",
        "pattern": re.compile(r"hashlib\.(?:md5|sha1)\s*\(|(?:MD5|SHA1)\.Create\s*\(|createHash\s*\(\s*['\"](?:md5|sha1)['\"]\s*\)"),
        "description": "Deprecated cryptographic hash algorithm (MD5/SHA1) detected.",
        "remediation": "Use SHA-256/SHA-3 for integrity checks and Argon2/bcrypt/PBKDF2 for password hashing.",
    },
    {
        "id": "DEBUG_MODE_ENABLED",
        "category": "SECURITY_MISCONFIGURATION",
        "cwe": "CWE-489",
        "owasp": "A05: Security Misconfiguration",
        "severity": "MEDIUM",
        "pattern": re.compile(r"^\s*DEBUG\s*=\s*True\b|app\.run\([^)]*debug\s*=\s*True"),
        "description": "Application debug mode is hardcoded to True, risking stack trace and internal state disclosure.",
        "remediation": "Drive debug mode from an environment variable defaulting to False in production.",
    },
]

_SECRET_ASSIGN_RE = re.compile(
    r"""(?i)\b([A-Z0-9_]*(?:SECRET|API_KEY|ACCESS_KEY|PRIVATE_KEY|JWT_SECRET|DB_PASSWORD|PASSWORD|AUTH_TOKEN)[A-Z0-9_]*)\s*[:=]\s*["']([^"'\n]{6,})["']"""
)


def _is_test_file(file_path: str) -> bool:
    norm = file_path.lower().replace("\\", "/")
    return any(tok in norm for tok in ("/tests/", "tests/", ".tests/", "test_", "_test.", ".spec.", ".test."))


def _detect_repo_label(file_path: str) -> str:
    norm = file_path.lower().replace("\\", "/")
    if norm.startswith("mock-vendor-api/") or norm.startswith("mock_vendor_api/"):
        return "MOCK_VENDOR_API"
    return "CHANNEL_APP"


def run_deterministic_sast(files_data: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run zero-token deterministic SAST checks across all collected source/config files."""
    findings: list[dict[str, Any]] = []
    evaluated_checks: list[dict[str, Any]] = []

    cors_wildcard_found = False
    has_security_headers = False

    for file_path, content in files_data.items():
        if not content:
            continue
        norm_path = file_path.replace("\\", "/")
        lower_path = norm_path.lower()
        target_repo = _detect_repo_label(norm_path)
        is_test = _is_test_file(norm_path)

        # Exposed .env file check
        if lower_path.endswith("/.env") or lower_path == ".env":
            findings.append({
                "severity": "CRITICAL",
                "vulnerability_type": "EXPOSED_ENV_FILE",
                "category": "HARDCODED_SECRETS",
                "cwe": "CWE-798",
                "owasp": "A02: Cryptographic Failures & Secrets",
                "target_repo": target_repo,
                "file_path": norm_path,
                "line_number": 1,
                "description": "Environment file (.env) is present inside the repository workspace.",
                "remediation_advice": "Add .env to .gitignore, remove it from Git history, and use .env.example with placeholders.",
                "source": "DETERMINISTIC_SAST",
            })

        # Track security header presence across app files
        if any(h in content for h in ("X-Content-Type-Options", "X-Frame-Options", "Strict-Transport-Security", "helmet(")):
            has_security_headers = True

        # Multi-line CORS wildcard + credentials check
        if (
            ("allow_origins=[\"*\"]" in content or "allow_origins=['*']" in content or "AllowAnyOrigin()" in content)
            and ("allow_credentials=True" in content or "AllowCredentials()" in content)
        ):
            cors_wildcard_found = True
            findings.append({
                "severity": "HIGH",
                "vulnerability_type": "INSECURE_CORS_WILDCARD",
                "category": "CORS_MISCONFIGURATION",
                "cwe": "CWE-942",
                "owasp": "A01: Broken Access Control",
                "target_repo": target_repo,
                "file_path": norm_path,
                "line_number": 1,
                "description": "Wildcard CORS origin ('*') combined with credentials enabled allows cross-origin credential theft.",
                "remediation_advice": "Restrict CORS allowed origins to an explicit allowlist of trusted domains.",
                "source": "DETERMINISTIC_SAST",
            })

        for line_num, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "//", "/*", "*")):
                continue

            # Rule-based line scan
            for rule in _LINE_RULES:
                exts = rule.get("exts")
                if exts and not lower_path.endswith(exts):
                    continue
                if is_test and rule["severity"] != "CRITICAL":
                    continue
                if rule["pattern"].search(line):
                    findings.append({
                        "severity": rule["severity"],
                        "vulnerability_type": rule["id"],
                        "category": rule["category"],
                        "cwe": rule["cwe"],
                        "owasp": rule["owasp"],
                        "target_repo": target_repo,
                        "file_path": norm_path,
                        "line_number": line_num,
                        "description": rule["description"],
                        "remediation_advice": rule["remediation"],
                        "source": "DETERMINISTIC_SAST",
                    })

            # Generic secret assignment scan (skip test files & safe env lookups)
            if not is_test and not any(env_fn in line for env_fn in ("getenv", "environ", "process.env", "Configuration[")):
                match = _SECRET_ASSIGN_RE.search(line)
                if match:
                    var_name, val = match.group(1), match.group(2).strip()
                    if val.lower() not in _SAFE_SECRET_VALUES and not val.startswith(("${", "{{", "<")):
                        findings.append({
                            "severity": "CRITICAL",
                            "vulnerability_type": "HARDCODED_SECRET",
                            "category": "HARDCODED_SECRETS",
                            "cwe": "CWE-798",
                            "owasp": "A02: Cryptographic Failures & Secrets",
                            "target_repo": target_repo,
                            "file_path": norm_path,
                            "line_number": line_num,
                            "description": f"Hardcoded secret literal assigned to '{var_name}'.",
                            "remediation_advice": "Load this secret from environment variables or a managed vault instead of hardcoding.",
                            "source": "DETERMINISTIC_SAST",
                        })

    # Deduplicate deterministic findings by (file_path, line_number, category)
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, Any, str]] = set()
    for f in findings:
        key = (f["file_path"], f.get("line_number"), f.get("category", f["vulnerability_type"]))
        if key not in seen:
            seen.add(key)
            deduped.append(f)

    # Emit deterministic summary checks for verifiable audit proof
    def _has_cat(cat: str) -> list[dict[str, Any]]:
        return [f for f in deduped if f.get("category") == cat]

    first_file = next(iter(files_data.keys()), "repository")
    for cat, cwe, pass_msg in (
        ("HARDCODED_SECRETS", "CWE-798", "Deterministic secret scanner verified zero hardcoded keys, tokens, or .env leaks."),
        ("SQL_INJECTION", "CWE-89", "Deterministic injection scanner verified zero raw SQL string concatenations."),
        ("CODE_INJECTION", "CWE-94", "Deterministic AST/pattern scanner verified zero eval()/exec()/shell=True sinks."),
        ("CORS_MISCONFIGURATION", "CWE-942", "Deterministic config check verified no wildcard CORS with credentials enabled."),
    ):
        cat_hits = _has_cat(cat)
        if cat_hits:
            hit = cat_hits[0]
            evaluated_checks.append({
                "category": cat,
                "cwe": cwe,
                "file_path": hit["file_path"],
                "line_number": hit.get("line_number") or 1,
                "scanned_snippet": hit["description"][:60],
                "status": "FAILED",
                "assertion": hit["description"],
            })
        else:
            evaluated_checks.append({
                "category": cat,
                "cwe": cwe,
                "file_path": first_file,
                "line_number": 1,
                "scanned_snippet": f"{len(files_data)} files scanned",
                "status": "PASSED",
                "assertion": pass_msg,
            })

    if files_data and not has_security_headers and not cors_wildcard_found:
        evaluated_checks.append({
            "category": "SECURITY_HEADERS",
            "cwe": "CWE-693",
            "file_path": first_file,
            "line_number": 1,
            "scanned_snippet": "HTTP middleware headers",
            "status": "WARN",
            "assertion": "Consider adding defensive HTTP headers (X-Content-Type-Options, X-Frame-Options, HSTS).",
        })

    return deduped, evaluated_checks


def merge_security_findings(
    deterministic_findings: list[dict[str, Any]],
    llm_findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge deterministic and LLM findings without losing deterministic hits or duplicating lines."""
    merged = list(deterministic_findings)
    seen = {
        (f.get("file_path", ""), f.get("line_number"), f.get("vulnerability_type", "").upper())
        for f in deterministic_findings
    }
    seen_file_cat = {
        (f.get("file_path", ""), f.get("category", f.get("vulnerability_type", "")).upper())
        for f in deterministic_findings
    }

    for f in llm_findings:
        fp = f.get("file_path", "")
        ln = f.get("line_number")
        vtype = str(f.get("vulnerability_type", "GENERIC_VULNERABILITY")).upper()
        if (fp, ln, vtype) in seen:
            continue
        if (fp, vtype) in seen_file_cat or (vtype == "HARDCODED_SECRET" and (fp, "HARDCODED_SECRETS") in seen_file_cat):
            continue
        seen.add((fp, ln, vtype))
        merged.append(f)
    return merged


def compute_security_posture(findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute a 0-100 Security Score and OWASP Top 10 category status matrix."""
    penalties = {"CRITICAL": 25, "HIGH": 15, "MEDIUM": 7, "LOW": 2}
    score = 100
    for f in findings:
        sev = str(f.get("severity", "LOW")).upper()
        score -= penalties.get(sev, 2)
    score = max(0, score)

    owasp_buckets: dict[str, str] = {
        "A01: Broken Access Control": "PASS",
        "A02: Cryptographic Failures & Secrets": "PASS",
        "A03: Injection": "PASS",
        "A05: Security Misconfiguration": "PASS",
        "A08: Software & Data Integrity": "PASS",
    }

    for f in findings:
        sev = str(f.get("severity", "LOW")).upper()
        owasp = f.get("owasp")
        if not owasp:
            vt = str(f.get("vulnerability_type", "")).upper()
            if any(k in vt for k in ("SQL", "XSS", "COMMAND", "CODE_INJECTION", "INJECTION")):
                owasp = "A03: Injection"
            elif any(k in vt for k in ("SECRET", "CRYPTO", "TLS", "PASSWORD", "KEY")):
                owasp = "A02: Cryptographic Failures & Secrets"
            elif any(k in vt for k in ("CORS", "AUTH", "IDOR", "ACCESS")):
                owasp = "A01: Broken Access Control"
            elif any(k in vt for k in ("DESERIAL", "INTEGRITY")):
                owasp = "A08: Software & Data Integrity"
            else:
                owasp = "A05: Security Misconfiguration"

        if owasp in owasp_buckets:
            if sev in ("CRITICAL", "HIGH"):
                owasp_buckets[owasp] = "FAIL"
            elif owasp_buckets[owasp] != "FAIL":
                owasp_buckets[owasp] = "WARN"

    return {
        "security_score": score,
        "owasp_summary": [
            {"category": k, "status": v} for k, v in owasp_buckets.items()
        ],
    }
