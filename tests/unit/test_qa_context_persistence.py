import shutil
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.routes.workflow import handle_qa_explanation_intent
from src.infrastructure.db.models import Base, ConversationORM, MessageORM, ProjectORM
from src.ports.llm_gateway import LLMProvider, LLMResponse, TokenUsage


def setup_in_memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    project = ProjectORM(name="Student Registration", target_framework="DOTNET_CSHARP")
    session.add(project)
    session.flush()

    conv = ConversationORM(project_id=project.id, title="Main Chat")
    session.add(conv)
    session.flush()

    msg1 = MessageORM(conversation_id=conv.id, sender_type="user", content="Can you give a summary for this SRS")
    msg2 = MessageORM(conversation_id=conv.id, sender_type="agent1", content="Here is the summary of Student Registration...")
    session.add_all([msg1, msg2])
    session.commit()

    return session, project


@pytest.mark.asyncio
async def test_handle_qa_explanation_reads_persisted_srs():
    print("[DEBUG] 1. Setting up in memory DB", flush=True)
    session, project = setup_in_memory_db()
    print("[DEBUG] 2. In memory DB setup done", flush=True)
    docs_dir = Path("workspace") / str(project.id) / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    srs_file = docs_dir / "SRS.md"
    srs_file.write_text("## 5. Security and identity\n- Validate JWT signature\n- Rate limiting: 20 req/60s", encoding="utf-8")
    print("[DEBUG] 3. SRS written", flush=True)

    captured_req = None

    async def fake_complete(req):
        nonlocal captured_req
        captured_req = req
        return LLMResponse(
            content="Point 5 covers Security and Identity: JWT validation and rate limiting.",
            provider=LLMProvider.GEMINI,
            model="gemini-3.8-flash",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
            latency_ms=450,
        )

    fake_adapter = MagicMock()
    fake_adapter.complete = AsyncMock(side_effect=fake_complete)

    fake_cfg = MagicMock()
    fake_cfg.provider = LLMProvider.GEMINI
    fake_cfg.model = "gemini-3.8-flash"
    fake_cfg.fallback_provider = None
    fake_cfg.fallback_model = None
    fake_cfg.adapter = fake_adapter

    try:
        print("[DEBUG] 4. Patching resolver", flush=True)
        with patch("src.api.routes.workflow.LLMProviderResolver") as MockResolver:
            MockResolver.return_value.resolve_agent_config.return_value = fake_cfg
            print("[DEBUG] 5. Calling handle_qa_explanation_intent", flush=True)

            resp = await handle_qa_explanation_intent(
                user_text="what is written in point 5of this SRS?",
                project_id=str(project.id),
                db=session,
            )
            print("[DEBUG] 6. Returned from handle_qa_explanation_intent", flush=True)

            assert resp is not None
            assert resp.status == "CONVERSATION"
            assert "Point 5 covers Security and Identity" in resp.assistant_reply

            assert captured_req is not None
            assert len(captured_req.messages) >= 3
            system_msg = captured_req.messages[0].content
            assert "5. Security and identity" in system_msg
            all_contents = [m.content for m in captured_req.messages]
            assert any("Can you give a summary for this SRS" in c for c in all_contents)
            assert any("Here is the summary" in c for c in all_contents)
            assert captured_req.messages[-1].content == "what is written in point 5of this SRS?"
            print("[DEBUG] 7. All assertions passed", flush=True)
    finally:
        session.close()
        proj_dir = Path("workspace") / str(project.id)
        if proj_dir.exists():
            shutil.rmtree(proj_dir, ignore_errors=True)
        print("[DEBUG] 8. Cleaned up", flush=True)
