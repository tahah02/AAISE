import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from src.domain.enums import AgentType
from src.ports.llm_gateway import ToolDefinition

AGENT_TOOL_ALLOWLIST: dict[AgentType, frozenset[str]] = {
    AgentType.DOC_REVIEWER: frozenset({"read_file", "write_file", "list_files"}),
    AgentType.MOCK_DEVELOPER: frozenset({"read_file", "write_file", "list_files"}),
    AgentType.MAIN_CODING: frozenset({"read_file", "write_file", "list_files"}),
    AgentType.QA_ENGINEER: frozenset(),
    AgentType.SECURITY_REVIEWER: frozenset({"read_file", "list_files"}),
}

FORBIDDEN_WRITE_EXTENSIONS: frozenset[str] = frozenset({
    ".bat",
    ".cmd",
    ".ps1",
    ".exe",
    ".dll",
    ".com",
    ".msi",
    ".vbs",
    ".scr",
    ".sh",
})

FORBIDDEN_WRITE_FILENAMES: frozenset[str] = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
})

SENSITIVE_ENV_EXACT: frozenset[str] = frozenset({
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "CUSTOM_LLM_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITLAB_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "DATABASE_URL",
})

SENSITIVE_ENV_SUFFIXES: tuple[str, ...] = (
    "_API_KEY",
    "_SECRET",
    "_SECRET_KEY",
    "_ACCESS_KEY",
    "_PRIVATE_KEY",
    "_TOKEN",
)


class ToolGatePolicy:
    @staticmethod
    def filter_allowed_tools(
        agent_type: AgentType,
        tools: list[ToolDefinition],
    ) -> list[ToolDefinition]:
        allowed = AGENT_TOOL_ALLOWLIST.get(agent_type, frozenset())
        return [t for t in tools if t.name in allowed]

    @staticmethod
    def validate_workspace_path(workspace_path: str, relative_path: str) -> Path:
        ws_resolved = Path(workspace_path).resolve()
        target = (ws_resolved / relative_path).resolve()
        if not target.is_relative_to(ws_resolved):
            raise PermissionError(f"Access denied: Path {target} outside workspace.")
        return target

    @staticmethod
    def validate_file_write(workspace_path: str, relative_path: str) -> Path:
        ws_resolved = Path(workspace_path).resolve()
        target = ToolGatePolicy.validate_workspace_path(workspace_path, relative_path)
        rel_parts = [p.lower() for p in target.relative_to(ws_resolved).parts]

        if ".git" in rel_parts:
            raise PermissionError(f"Tool gate blocked write inside .git directory: {relative_path}")

        fname = target.name.lower()
        if fname in FORBIDDEN_WRITE_FILENAMES or fname.startswith(".env."):
            raise PermissionError(f"Tool gate blocked write to sensitive file: {relative_path}")

        if target.suffix.lower() in FORBIDDEN_WRITE_EXTENSIONS:
            raise PermissionError(
                f"Tool gate blocked write to disallowed executable file type '{target.suffix}': {relative_path}"
            )

        return target

    @staticmethod
    def _is_sensitive_env_key(key: str) -> bool:
        upper = key.upper()
        return (
            upper in SENSITIVE_ENV_EXACT
            or upper.endswith(SENSITIVE_ENV_SUFFIXES)
            or any(tok in upper for tok in ("_API_KEY", "_SECRET", "_TOKEN", "_PASSWORD", "BEDROCK"))
        )

    @staticmethod
    def scrub_subprocess_env(
        base_env: Mapping[str, str] | None = None,
        extra_env: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        source = base_env if base_env is not None else os.environ
        scrubbed: dict[str, str] = {}
        for key, val in source.items():
            if ToolGatePolicy._is_sensitive_env_key(key):
                continue
            scrubbed[key] = val
        if extra_env:
            for key, val in extra_env.items():
                if ToolGatePolicy._is_sensitive_env_key(key):
                    continue
                scrubbed[key] = val
        return scrubbed

    @staticmethod
    def record_tool_execution(
        db: Any,
        agent_execution_id: object | None,
        tool_name: str,
        arguments: str | dict[str, Any],
        output_result: str,
        exit_code: int = 0,
    ) -> object | None:
        if db is None or agent_execution_id is None:
            return None
        import json
        import uuid

        from src.infrastructure.db.models import ToolExecutionORM

        exec_uuid = (
            agent_execution_id
            if isinstance(agent_execution_id, uuid.UUID)
            else uuid.UUID(str(agent_execution_id))
        )
        args_str = json.dumps(arguments, default=str)[:2000] if isinstance(arguments, dict) else str(arguments)[:2000]
        row = ToolExecutionORM(
            agent_execution_id=exec_uuid,
            tool_name=tool_name[:100],
            input_arguments=args_str,
            output_result=(output_result or "")[:2000],
            exit_code=exit_code,
        )
        db.add(row)
        db.flush()
        return row
