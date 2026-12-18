import io
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException, UploadFile
from pydantic import SecretStr

from src.application.agents.security_reviewer import SecurityReviewerAgent
from src.domain.enums import AgentType, LLMProvider, RepositoryType
from src.infrastructure.config import Settings
from src.infrastructure.logging_sanitizer import SecretRedactingFilter, redact_sensitive_text
from src.ports.agent import AgentContext
from src.ports.llm_gateway import LLMResponse, TokenUsage


def test_settings_api_keys_are_secret_str_and_masked_in_repr() -> None:
    cfg = Settings(
        GEMINI_API_KEY="AIzaSyFakeSecretValueForTesting1234567890",
        GROQ_API_KEY="gsk_fakeSecretGroqKeyForTesting1234567890",
        AWS_BEARER_TOKEN_BEDROCK="bedrock-api-key-superSecretToken1234567890",
    )
    assert isinstance(cfg.GEMINI_API_KEY, SecretStr)
    assert isinstance(cfg.GROQ_API_KEY, SecretStr)
    assert isinstance(cfg.AWS_BEARER_TOKEN_BEDROCK, SecretStr)

    serialized = f"{repr(cfg)} {str(cfg)}"
    assert "AIzaSyFakeSecretValueForTesting1234567890" not in serialized
    assert "gsk_fakeSecretGroqKeyForTesting1234567890" not in serialized
    assert "bedrock-api-key-superSecretToken1234567890" not in serialized
    assert cfg.get_secret("GEMINI_API_KEY") == "AIzaSyFakeSecretValueForTesting1234567890"
    assert cfg.get_secret("AWS_BEARER_TOKEN_BEDROCK") == "bedrock-api-key-superSecretToken1234567890"


def test_redact_sensitive_text_scrubs_provider_keys_jwts_and_db_uris() -> None:
    raw = (
        "Failed calling provider with key AIzaSyFakeSecretKeyValue123456789012345 "
        "and gsk_FakeGroqKeyValue12345678901234567890 "
        "and bedrock-api-key-YmVkcm9jay5hbWF6b25hd3MuY29tL1Rlc3RUb2tlbg== "
        "and db postgresql://admin:SuperSecretPass99@db.internal:5432/prod "
        "and jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    scrubbed = redact_sensitive_text(raw)
    assert "AIzaSyFakeSecretKeyValue" not in scrubbed
    assert "gsk_FakeGroqKeyValue" not in scrubbed
    assert "YmVkcm9jay5hbWF6b25hd3MuY29t" not in scrubbed
    assert "SuperSecretPass99" not in scrubbed
    assert "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c" not in scrubbed
    assert "[REDACTED]" in scrubbed


def test_log_filter_redacts_message_and_args() -> None:
    log_filter = SecretRedactingFilter()
    record = logging.LogRecord(
        name="aaise.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Upstream auth failed for token %s",
        args=("sk-or-v1-superSecretOpenRouterKey1234567890",),
        exc_info=None,
    )
    assert log_filter.filter(record) is True
    rendered = record.getMessage()
    assert "sk-or-v1-superSecretOpenRouterKey1234567890" not in rendered
    assert "[REDACTED]" in rendered


def test_security_reviewer_excludes_env_from_cloud_payload_and_persists_metadata_only(tmp_path: Path) -> None:
    secret_val = "LIVE_SUPER_SECRET_DB_PASSWORD_987654321"
    (tmp_path / ".env").write_text(f"DB_PASSWORD={secret_val}\nAPI_TOKEN=tok_live_999\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("STRIPE_KEY=sk_live_abc123456789\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("DB_PASSWORD=changeme\n", encoding="utf-8")
    (tmp_path / "server.key").write_text("-----BEGIN PRIVATE KEY-----\nSECRET\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("def health():\n    return {'status': 'ok'}\n", encoding="utf-8")

    agent = SecurityReviewerAgent(resolver=MagicMock(), git_service=MagicMock())
    assert not hasattr(agent, "_generate_fallback_checks")

    collected = agent._collect_repo_files(str(tmp_path))
    assert "app.py" in collected
    assert ".env" not in collected
    assert ".env.local" not in collected
    assert "server.key" not in collected
    assert secret_val not in str(collected)

    local_findings = agent._scan_local_secret_files(str(tmp_path))
    assert len(local_findings) >= 2
    serialized_findings = str(local_findings)
    assert secret_val not in serialized_findings
    assert "tok_live_999" not in serialized_findings
    assert "sk_live_abc123456789" not in serialized_findings
    assert any(f["cwe"] == "CWE-798" and "[REDACTED_SECRET]" in f["scanned_snippet"] for f in local_findings)


@pytest.mark.asyncio
async def test_security_reviewer_execute_never_sends_env_to_llm(tmp_path: Path) -> None:
    channel_repo = tmp_path / "channel-app"
    channel_repo.mkdir()
    secret_val = "ULTRA_SECRET_BEDROCK_CRED_XYZ123"
    (channel_repo / ".env").write_text(f"AWS_BEARER_TOKEN_BEDROCK={secret_val}\n", encoding="utf-8")
    (channel_repo / "main.py").write_text("print('hello')\n", encoding="utf-8")

    captured_prompts: list[str] = []

    async def fake_execute_llm(context: AgentContext, messages, **kwargs) -> LLMResponse:
        for msg in messages:
            captured_prompts.append(str(msg.content))
        return LLMResponse(
            content='{"summary": "Scan complete.", "findings": []}',
            model="test-model",
            provider=LLMProvider.GEMINI,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
            finish_reason="stop",
            latency_ms=5.0,
        )

    git_service = MagicMock()
    git_service.get_repository_path.side_effect = lambda project_id, repo_type: (
        str(channel_repo) if repo_type == RepositoryType.CHANNEL_APP else str(tmp_path / "nonexistent-mock")
    )

    agent = SecurityReviewerAgent(resolver=MagicMock(), git_service=git_service)
    agent.execute_llm = AsyncMock(side_effect=fake_execute_llm)

    ctx = AgentContext(
        project_id=uuid4(),
        task_id=uuid4(),
        agent_execution_id=uuid4(),
        workspace_path=str(tmp_path),
        input_data={"mock_api_enabled": False},
    )
    result = await agent.execute(ctx, "Run security audit")
    assert result.success is False
    assert all(secret_val not in p for p in captured_prompts)
    assert secret_val not in str(result.metadata)
    assert result.metadata["critical_or_high_count"] >= 1


@pytest.mark.asyncio
async def test_multipart_upload_rejects_oversized_single_file_and_total_payload() -> None:
    from src.api.routes.workflow import start_workflow_multipart_endpoint

    oversized_bytes = b"a" * (10 * 1024 * 1024 + 1024)
    big_file = UploadFile(filename="huge.txt", file=io.BytesIO(oversized_bytes))

    with pytest.raises(HTTPException) as exc_info:
        await start_workflow_multipart_endpoint(
            background_tasks=BackgroundTasks(),
            project_id=str(uuid4()),
            project_name="Test",
            user_requirement="Test",
            target_agent=None,
            files=[big_file],
            db=MagicMock(),
        )
    assert exc_info.value.status_code == 413

    chunk_9mb = b"b" * (9 * 1024 * 1024)
    three_files = [
        UploadFile(filename=f"part_{i}.txt", file=io.BytesIO(chunk_9mb))
        for i in range(3)
    ]
    with pytest.raises(HTTPException) as total_exc:
        await start_workflow_multipart_endpoint(
            background_tasks=BackgroundTasks(),
            project_id=str(uuid4()),
            project_name="Test",
            user_requirement="Test",
            target_agent=None,
            files=three_files,
            db=MagicMock(),
        )
    assert total_exc.value.status_code == 413
