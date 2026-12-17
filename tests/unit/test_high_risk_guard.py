import pytest

from src.application.guardrails.high_risk_guard import HighRiskGuard


def test_git_remote_url_blocks_ssrf_and_non_https_schemes():
    unsafe_urls = [
        "file:///C:/Users/secret/repo.git",
        "http://github.com/org/repo.git",
        "https://localhost:8081/repo.git",
        "https://127.0.0.1/repo.git",
        "https://169.254.169.254/latest/meta-data",
        "https://192.168.1.10/internal/repo.git",
        "https://10.0.0.5/repo.git",
        "https://internal.local/repo.git",
    ]
    for url in unsafe_urls:
        ok, err = HighRiskGuard.validate_git_remote_url(url)
        assert ok is False, f"Expected unsafe URL to be blocked: {url}"
        assert err

    for safe in (
        "https://github.com/org/channel-app.git",
        "https://gitlab.com/team/mock-vendor-api.git",
        "https://bitbucket.org/org/repo.git",
    ):
        ok, err = HighRiskGuard.validate_git_remote_url(safe)
        assert ok is True
        assert err is None


def test_pre_push_secret_scan_catches_env_files_and_plaintext_keys(tmp_path):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    (repo / "Program.cs").write_text("var app = builder.Build();", encoding="utf-8")
    assert HighRiskGuard.scan_repo_for_secret_leaks(repo) == []

    (repo / ".env").write_text("SECRET=123", encoding="utf-8")
    (repo / "appsettings.json").write_text('{"Key": "sk-1234567890abcdef1234567890"}', encoding="utf-8")
    leaks = HighRiskGuard.scan_repo_for_secret_leaks(repo)
    assert len(leaks) == 2
    assert any(".env" in item for item in leaks)
    assert any("appsettings.json" in item for item in leaks)


def test_sensitive_file_access_blocks_git_config_and_env_but_allows_source(tmp_path):
    ws = tmp_path / "proj"
    (ws / "channel-app" / ".git").mkdir(parents=True)
    (ws / "channel-app" / ".git" / "config").write_text("url = https://ghp_secret@github.com/u/r.git", encoding="utf-8")
    (ws / "channel-app" / ".env").write_text("GEMINI_API_KEY=secret", encoding="utf-8")
    (ws / "channel-app" / "Program.cs").write_text("// safe", encoding="utf-8")

    with pytest.raises(PermissionError):
        HighRiskGuard.validate_sensitive_file_access(ws, "channel-app/.git/config")
    with pytest.raises(PermissionError):
        HighRiskGuard.validate_sensitive_file_access(ws, "channel-app/.env")
    with pytest.raises(PermissionError):
        HighRiskGuard.validate_sensitive_file_access(ws, "../outside.txt")

    resolved = HighRiskGuard.validate_sensitive_file_access(ws, "channel-app/Program.cs")
    assert resolved.name == "Program.cs"
