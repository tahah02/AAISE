import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlparse

_SKIP_SCAN_DIRS = frozenset({
    ".git",
    "bin",
    "obj",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    "dist",
    "build",
})

_SENSITIVE_FILENAMES = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
})

_SENSITIVE_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx"})

_SECRET_CONTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/Stripe API key", re.compile(r"\bsk-[a-zA-Z0-9_-]{20,}\b")),
    ("GitHub PAT", re.compile(r"\bghp_[a-zA-Z0-9]{36,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Private Key block", re.compile(r"-----BEGIN[ A-Z0-9_-]*PRIVATE KEY-----")),
)


class HighRiskGuard:
    @staticmethod
    def validate_git_remote_url(remote_url: str) -> tuple[bool, str | None]:
        raw = (remote_url or "").strip()
        if not raw:
            return False, "Remote repository URL is empty."

        parsed = urlparse(raw)
        if parsed.scheme.lower() != "https":
            return False, f"Blocked remote URL scheme '{parsed.scheme or 'none'}': only HTTPS Git remotes are allowed."

        host = (parsed.hostname or "").strip().lower()
        if not host or host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal", ".localhost")):
            return False, f"Blocked internal/local remote host '{host}' (SSRF protection)."

        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False, f"Blocked private/loopback IP remote host '{host}' (SSRF protection)."
        except ValueError:
            if "." not in host:
                return False, f"Blocked invalid remote hostname '{host}'."

        return True, None

    @staticmethod
    def scan_repo_for_secret_leaks(repo_path: str | Path) -> list[str]:
        root = Path(repo_path)
        if not root.exists():
            return []

        findings: list[str] = []
        for cur_root, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP_SCAN_DIRS]
            for fname in files:
                fpath = Path(cur_root) / fname
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                lower_name = fname.lower()

                if (
                    (lower_name in _SENSITIVE_FILENAMES or (lower_name.startswith(".env.") and lower_name not in {".env.example", ".env.sample"}))
                    or fpath.suffix.lower() in _SENSITIVE_EXTENSIONS
                ):
                    findings.append(f"`{rel}` (sensitive environment/key file)")
                    continue

                try:
                    if fpath.stat().st_size > 262_144:
                        continue
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

                for label, rx in _SECRET_CONTENT_PATTERNS:
                    if rx.search(text):
                        findings.append(f"`{rel}` (detected plaintext {label})")
                        break

        return findings

    @staticmethod
    def validate_sensitive_file_access(workspace_dir: Path, relative_path: str) -> Path:
        ws_resolved = workspace_dir.resolve()
        clean_path = (relative_path or "").lstrip("/\\")
        full_path = (ws_resolved / clean_path).resolve()

        if not full_path.is_relative_to(ws_resolved):
            raise PermissionError("Access denied: outside workspace bounds.")

        rel_parts = [p.lower() for p in full_path.relative_to(ws_resolved).parts]
        if ".git" in rel_parts:
            raise PermissionError("Access denied: reading internal .git metadata/config is blocked.")

        fname = full_path.name.lower()
        if (
            fname in _SENSITIVE_FILENAMES
            or (fname.startswith(".env.") and fname not in {".env.example", ".env.sample"})
            or full_path.suffix.lower() in _SENSITIVE_EXTENSIONS
        ):
            raise PermissionError(f"Access denied: sensitive file '{clean_path}' cannot be exposed.")

        return full_path
