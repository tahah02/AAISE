import tempfile
import uuid
from pathlib import Path

import pytest

from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType
from src.domain.tools import (
    execute_file_read,
    execute_file_write,
    execute_list_files,
    get_file_read_tool,
    get_file_write_tool,
    get_list_files_tool,
)
from src.ports.agent import AgentContext, AgentResult, IAgent
from src.ports.llm_gateway import ToolDefinition


class DummyAgent(BaseAgent):
    def get_system_prompt(self, context: AgentContext) -> str:
        return "You are a test agent."

    def get_tools(self) -> list[ToolDefinition]:
        return [get_file_read_tool(), get_file_write_tool(), get_list_files_tool()]

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        return AgentResult(
            success=True,
            summary="Execution completed successfully",
            artifacts_created=["dummy.txt"],
        )


def test_agent_implements_protocol():
    agent = DummyAgent(
        agent_type=AgentType.DOC_REVIEWER,
        resolver=None,  # type: ignore
    )
    assert isinstance(agent, IAgent)
    assert agent.agent_type == AgentType.DOC_REVIEWER


def test_agent_context_and_result():
    context = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path="/tmp/test",
    )
    assert context.target_framework == "fastapi"

    result = AgentResult(success=True, summary="All good")
    assert result.success is True
    assert result.error_message is None


def test_tools_file_operations_in_workspace():
    with tempfile.TemporaryDirectory() as tmp_dir:
        # 1. Write file
        msg = execute_file_write(tmp_dir, "docs/test.md", "# Test Content")
        assert "Successfully wrote" in msg
        assert (Path(tmp_dir) / "docs/test.md").exists()

        # 2. Read file
        content = execute_file_read(tmp_dir, "docs/test.md")
        assert content == "# Test Content"

        # 3. List files
        files = execute_list_files(tmp_dir)
        assert "docs/test.md" in files


def test_tools_reject_path_traversal():
    with tempfile.TemporaryDirectory() as tmp_dir:
        with pytest.raises(PermissionError):
            execute_file_write(tmp_dir, "../outside.txt", "evil")

        with pytest.raises(PermissionError):
            execute_file_read(tmp_dir, "../../secret.txt")


@pytest.mark.asyncio
async def test_base_agent_applies_custom_system_prompt():
    import uuid
    from types import SimpleNamespace

    from src.domain.agent_base import BaseAgent
    from src.domain.enums import AgentType, LLMProvider
    from src.ports.agent import AgentContext, AgentResult
    from src.ports.llm_gateway import LLMMessage, LLMResponse, TokenUsage

    captured_requests = []

    class CapturingAdapter:
        async def complete(self, request):
            captured_requests.append(request)
            return LLMResponse(
                provider=request.provider,
                model=request.model,
                content="ok",
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                latency_ms=10,
                finish_reason="stop",
            )

    class StubResolver:
        def resolve_agent_config(self, session, project_id, agent):
            return SimpleNamespace(
                provider=LLMProvider.GEMINI,
                model="gemini-flash-latest",
                fallback_provider=None,
                fallback_model=None,
                adapter=CapturingAdapter(),
                custom_system_prompt="Always enforce strict RFC 7807 ProblemDetails.",
            )

    class DummyAgent(BaseAgent):
        def get_system_prompt(self, context):
            return "Base system prompt"

        def get_tools(self):
            return []

        async def execute(self, context, input_text):
            return AgentResult(success=True, summary="ok")

    agent = DummyAgent(AgentType.MAIN_CODING, StubResolver())
    ctx = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=".",
    )
    msgs = [
        LLMMessage(role="system", content="Base system prompt"),
        LLMMessage(role="user", content="Build API"),
    ]
    await agent.execute_llm(ctx, msgs)

    assert len(captured_requests) == 1
    sys_msg = captured_requests[0].messages[0]
    assert sys_msg.role == "system"
    assert "Base system prompt" in sys_msg.content
    assert "Always enforce strict RFC 7807 ProblemDetails." in sys_msg.content


@pytest.mark.asyncio
async def test_base_agent_tracks_actual_fallback_provider_and_model(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from src.domain.enums import LLMProvider
    from src.domain.exceptions import LLMRateLimitError
    from src.infrastructure.llm.litellm_adapter import LiteLLMAdapter
    from src.infrastructure.llm.provider_resolver import LLMProviderResolver
    from src.ports.llm_gateway import LLMMessage, LLMRequest, LLMResponse, TokenUsage

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    async def fake_complete(req: LLMRequest) -> LLMResponse:
        if req.provider == LLMProvider.BEDROCK:
            raise LLMRateLimitError("bedrock", req.model, "429 rate limited")
        return LLMResponse(
            provider=req.provider,
            model=req.model,
            content="Fallback result",
            usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
            latency_ms=75,
            finish_reason="stop",
        )

    adapter = MagicMock(spec=LiteLLMAdapter)
    adapter.complete = AsyncMock(side_effect=fake_complete)
    resolver = LLMProviderResolver(litellm_adapter=adapter)

    tracker = MagicMock()
    agent = DummyAgent(AgentType.DOC_REVIEWER, resolver=resolver, tracker=tracker, db=None)
    ctx = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=".",
    )

    resp = await agent.execute_llm(ctx, [LLMMessage(role="user", content="Check specs")])
    assert resp.provider == LLMProvider.GEMINI
    assert resp.model == "gemini-2.5-flash"
    tracker.record_invocation.assert_called_once()
    call_kwargs = tracker.record_invocation.call_args.kwargs
    assert call_kwargs["provider"] == LLMProvider.GEMINI
    assert call_kwargs["model_name"] == "gemini-2.5-flash"
