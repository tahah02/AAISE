from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.orchestration.orchestrator_service import OrchestratorService
from src.domain.enums import AgentType
from src.infrastructure.db.models import Base, ProjectAgentConfigORM, ProjectORM
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService


@pytest.mark.asyncio
async def test_live_llm_minimal_brd_smoke():
    if os.environ.get("AAISE_RUN_LIVE_SMOKE", "").strip() != "1":
        pytest.skip("Set AAISE_RUN_LIVE_SMOKE=1 to run live LLM smoke test.")

    provider = os.environ.get("AAISE_SMOKE_PROVIDER", "gemini").strip().lower()
    model = os.environ.get("AAISE_SMOKE_MODEL", "gemini-3.5-flash-lite").strip()

    key_env_by_provider = {
        "gemini": "GEMINI_API_KEY",
        "groq": "GROQ_API_KEY",
        "openai": "OPENAI_API_KEY",
        "bedrock": "AWS_BEARER_TOKEN_BEDROCK",
        "openrouter": "OPENROUTER_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }
    required_key = key_env_by_provider.get(provider)
    if required_key and not os.environ.get(required_key, "").strip():
        pytest.skip(f"{required_key} is not configured for live LLM smoke test.")

    tmp = Path(tempfile.mkdtemp(prefix="aaise_live_smoke_"))
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)()
    try:
        project = ProjectORM(name="Live Smoke Ping API", target_framework="PYTHON_FASTAPI")
        session.add(project)
        session.flush()
        for agent_enum in AgentType:
            session.add(
                ProjectAgentConfigORM(
                    project_id=project.id,
                    agent_type=agent_enum.value,
                    is_enabled=agent_enum in (AgentType.DOC_REVIEWER, AgentType.MAIN_CODING),
                    provider=provider,
                    model_name=model,
                )
            )
        session.commit()

        service = OrchestratorService(
            db=session,
            resolver=LLMProviderResolver(),
            git_service=GitService(db=session, base_workspace_dir=str(tmp)),
            tracker=TokenTrackerService(db=session),
        )
        state = await service.start_workflow(
            project_id=project.id,
            user_requirement=(
                "Build a minimal Python FastAPI health-check API with one endpoint: "
                "GET /health returning 200 OK with {'status': 'healthy'}. No database or auth."
            ),
        )
        ws = Path(str(state["workspace_path"]))
        tdd = ws / "docs" / "TECHNICAL_DESIGN.md"
        assert tdd.exists()
        assert len(tdd.read_text(encoding="utf-8").strip()) > 100
    finally:
        session.close()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)
