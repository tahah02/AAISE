import pytest
from pathlib import Path

from src.application.guardrails.tool_gate import ToolGatePolicy
from src.domain.enums import AgentType
from src.domain.tools import (
    execute_file_write,
    execute_file_read,
    get_file_read_tool,
    get_file_write_tool,
    get_list_files_tool,
)
from src.ports.llm_gateway import ToolDefinition, ToolParameterSchema


def test_tool_allowlist_enforces_least_privilege_per_agent():
    all_tools = [
        get_file_read_tool(),
        get_file_write_tool(),
        get_list_files_tool(),
        ToolDefinition(
            name="exec_shell",
            description="Unlisted dangerous tool",
            parameters=ToolParameterSchema(type="object", properties={}),
        ),
    ]

    sec_tools = [t.name for t in ToolGatePolicy.filter_allowed_tools(AgentType.SECURITY_REVIEWER, all_tools)]
    assert sec_tools == ["read_file", "list_files"]
    assert "write_file" not in sec_tools
    assert "exec_shell" not in sec_tools

    qa_tools = ToolGatePolicy.filter_allowed_tools(AgentType.QA_ENGINEER, all_tools)
    assert qa_tools == []

    coder_tools = [t.name for t in ToolGatePolicy.filter_allowed_tools(AgentType.MAIN_CODING, all_tools)]
    assert coder_tools == ["read_file", "write_file", "list_files"]
    assert "exec_shell" not in coder_tools


def test_file_write_blocks_git_hooks_env_and_executable_extensions(tmp_path):
    ws = tmp_path / "proj"
    ws.mkdir()

    blocked_paths = [
        ".git/hooks/pre-commit",
        "channel-app/.git/config",
        ".env",
        "channel-app/.env.production",
        "scripts/drop.ps1",
        "run.bat",
        "payload.exe",
        "evil.cmd",
    ]
    for rel in blocked_paths:
        with pytest.raises(PermissionError):
            execute_file_write(str(ws), rel, "malicious")

    # Safe source files pass cleanly
    execute_file_write(str(ws), "channel-app/Program.cs", "Console.WriteLine();")
    assert (ws / "channel-app" / "Program.cs").exists()


def test_workspace_path_blocks_sibling_prefix_traversal(tmp_path):
    ws = tmp_path / "proj"
    sibling = tmp_path / "proj_secret"
    ws.mkdir()
    sibling.mkdir()
    (sibling / "keys.txt").write_text("secret", encoding="utf-8")

    with pytest.raises(PermissionError):
        execute_file_read(str(ws), "../proj_secret/keys.txt")

    with pytest.raises(PermissionError):
        execute_file_write(str(ws), "../proj_secret/hijack.cs", "bad")


def test_scrub_subprocess_env_strips_platform_api_keys_and_keeps_runtime_vars():
    raw_env = {
        "PATH": "C:\\Windows\\System32",
        "SYSTEMROOT": "C:\\Windows",
        "GEMINI_API_KEY": "AIza-super-secret",
        "GROQ_API_KEY": "gsk_super_secret",
        "OPENROUTER_API_KEY": "sk-or-secret",
        "OPENAI_API_KEY": "sk-openai-secret",
        "GITHUB_TOKEN": "ghp_1234567890",
        "CUSTOM_VENDOR_SECRET": "topsecret",
        "DATABASE_URL": "sqlite:///./data/aaise.db",
    }
    clean = ToolGatePolicy.scrub_subprocess_env(
        raw_env,
        extra_env={"PORT": "5001", "MOCK_VENDOR_URL": "http://127.0.0.1:5100"},
    )

    assert clean["PATH"] == "C:\\Windows\\System32"
    assert clean["PORT"] == "5001"
    assert clean["MOCK_VENDOR_URL"] == "http://127.0.0.1:5100"
    for leaked in (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "GITHUB_TOKEN",
        "CUSTOM_VENDOR_SECRET",
        "DATABASE_URL",
    ):
        assert leaked not in clean
