import uuid

import pytest

from src.application.routing.conversational_brain import (
    BrainDecision,
    ConversationalBrain,
    build_agent_tools,
)
from src.domain.enums import LLMProvider
from src.infrastructure.db.models import ProjectORM
from src.ports.llm_gateway import LLMRequest, LLMResponse, TokenUsage, ToolCall


class _FakeGateway:
    def __init__(self, response: LLMResponse) -> None:
        self.response = response
        self.last_request: LLMRequest | None = None

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.last_request = request
        return self.response

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return []


def test_build_agent_tools_exposes_all_five_agents_and_full_pipeline():
    names = [t.name for t in build_agent_tools()]
    assert names == [
        "run_agent1_docs",
        "run_agent2_mock_api",
        "run_agent3_main_coder",
        "run_agent4_qa",
        "run_agent5_security",
        "run_full_pipeline",
    ]


@pytest.mark.asyncio
async def test_conversational_brain_returns_chat_reply_when_no_tool_called(tmp_path, monkeypatch):
    proj = ProjectORM(
        id=uuid.uuid4(),
        name="Beneficiary Module",
        target_framework="PYTHON_FASTAPI",
        status="ACTIVE",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "SRS.md").write_text("# SRS\nAdd beneficiary flow.\n", encoding="utf-8")
    monkeypatch.setattr(
        "src.application.routing.conversational_brain.resolve_project_workspace",
        lambda project_id, project_name=None, db=None, base_dir="./workspace": tmp_path,
    )

    fake = _FakeGateway(
        LLMResponse(
            provider=LLMProvider.BEDROCK,
            model="global.anthropic.claude-sonnet-4-6",
            content="I found 2 gaps in your SRS: (1) Auth method missing, (2) IBAN uniqueness rule unclear.",
            tool_calls=None,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=40, total_tokens=140),
            latency_ms=200,
            finish_reason="stop",
        )
    )
    brain = ConversationalBrain(adapter_override=fake)
    decision: BrainDecision = await brain.evaluate(
        user_text="ye SRS dekho ismein kya gaps hain?",
        project=proj,
        is_document_upload=True,
    )

    assert decision.mode == "chat"
    assert "2 gaps" in decision.reply_text
    assert decision.tool_name is None
    assert decision.tokens_used == 140
    assert fake.last_request is not None
    assert fake.last_request.tools is not None
    assert len(fake.last_request.tools) == 6
    assert "Add beneficiary flow." in fake.last_request.messages[0].content


@pytest.mark.asyncio
async def test_conversational_brain_dispatches_agent_tool_with_synthesized_decisions(tmp_path, monkeypatch):
    proj = ProjectORM(
        id=uuid.uuid4(),
        name="Beneficiary Module",
        target_framework="PYTHON_FASTAPI",
        status="ACTIVE",
    )
    monkeypatch.setattr(
        "src.application.routing.conversational_brain.resolve_project_workspace",
        lambda project_id, project_name=None, db=None, base_dir="./workspace": tmp_path,
    )

    fake = _FakeGateway(
        LLMResponse(
            provider=LLMProvider.BEDROCK,
            model="global.anthropic.claude-sonnet-4-6",
            content="Generating TDD with your agreed decisions.",
            tool_calls=[
                ToolCall(
                    id="call_1",
                    name="run_agent1_docs",
                    arguments={
                        "action": "tdd",
                        "instructions": "Generate TDD from SRS.md using JWT auth, unique IBAN constraint, and .NET C#.",
                        "target_framework": "DOTNET_CSHARP",
                    },
                )
            ],
            usage=TokenUsage(prompt_tokens=150, completion_tokens=60, total_tokens=210),
            latency_ms=300,
            finish_reason="tool_calls",
        )
    )
    brain = ConversationalBrain(adapter_override=fake)
    decision = await brain.evaluate(
        user_text="chal ab TDD bana de .NET C# mein",
        project=proj,
    )

    assert decision.mode == "dispatch"
    assert decision.tool_name == "run_agent1_docs"
    assert decision.solo_agent == "agent1"
    assert decision.doc_action == "tdd"
    assert decision.target_framework == "DOTNET_CSHARP"
    assert "JWT auth" in (decision.instructions or "")
    assert decision.tokens_used == 210
