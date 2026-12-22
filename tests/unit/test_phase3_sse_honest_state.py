import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.routes.projects import get_project_messages
from src.api.routes.workflow import stream_workflow_events
from src.infrastructure.db.models import (
    Base,
    HumanApprovalORM,
    ProjectORM,
    WorkflowCheckpointORM,
    WorkflowRunORM,
)


class _FakeRequest:
    def __init__(self) -> None:
        self.disconnected = False

    async def is_disconnected(self) -> bool:
        return self.disconnected


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


async def _collect_sse_events(streaming_resp) -> list[dict]:
    events: list[dict] = []
    async for chunk in streaming_resp.body_iterator:
        text = chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
        for line in text.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


@pytest.mark.asyncio
async def test_sse_streams_until_real_terminal_state(db_session) -> None:
    proj = ProjectORM(name="SSEProj", target_framework="fastapi", status="ACTIVE")
    db_session.add(proj)
    db_session.flush()
    run = WorkflowRunORM(project_id=proj.id, current_phase="SPECIFICATION", status="RUNNING")
    db_session.add(run)
    db_session.commit()

    async def _transition_run() -> None:
        await asyncio.sleep(0.12)
        run.current_phase = "DEVELOPMENT"
        db_session.commit()
        await asyncio.sleep(0.12)
        run.current_phase = "COMPLETED"
        run.status = "COMPLETED"
        db_session.commit()

    updater = asyncio.create_task(_transition_run())
    resp = await stream_workflow_events(
        run_id=run.id,
        request=_FakeRequest(),  # type: ignore[arg-type]
        poll_interval=0.05,
        max_seconds=3.0,
        db=db_session,
    )
    events = await _collect_sse_events(resp)
    await updater

    event_types = [e["event"] for e in events]
    assert event_types[0] == "phase_started"
    assert "phase_changed" in event_types
    assert event_types[-1] == "stream_end"
    assert events[-1]["terminal"] is True
    assert events[-1]["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_sse_never_claims_complete_on_timeout_while_running(db_session) -> None:
    proj = ProjectORM(name="SSETimeout", target_framework="fastapi", status="ACTIVE")
    db_session.add(proj)
    db_session.flush()
    run = WorkflowRunORM(project_id=proj.id, current_phase="DEVELOPMENT", status="RUNNING")
    db_session.add(run)
    db_session.commit()

    resp = await stream_workflow_events(
        run_id=run.id,
        request=_FakeRequest(),  # type: ignore[arg-type]
        poll_interval=0.05,
        max_seconds=0.2,
        db=db_session,
    )
    events = await _collect_sse_events(resp)
    assert events[-1]["event"] == "stream_timeout"
    assert events[-1]["terminal"] is False
    assert events[-1]["status"] == "RUNNING"


@pytest.mark.asyncio
async def test_sse_emits_approval_and_pauses_when_awaiting_approval(db_session) -> None:
    proj = ProjectORM(name="SSEApproval", target_framework="fastapi", status="ACTIVE")
    db_session.add(proj)
    db_session.flush()
    run = WorkflowRunORM(project_id=proj.id, current_phase="SPEC_APPROVAL", status="AWAITING_APPROVAL")
    db_session.add(run)
    db_session.flush()
    app = HumanApprovalORM(
        workflow_run_id=run.id,
        gate_type="SPECIFICATION",
        status="PENDING",
        prompt_text="Approve spec?",
    )
    db_session.add(app)
    db_session.commit()

    resp = await stream_workflow_events(
        run_id=run.id,
        request=_FakeRequest(),  # type: ignore[arg-type]
        poll_interval=0.05,
        max_seconds=1.0,
        db=db_session,
    )
    events = await _collect_sse_events(resp)
    assert any(e["event"] == "approval_requested" and e["approval_id"] == str(app.id) for e in events)
    assert events[-1]["event"] == "stream_end"
    assert events[-1]["status"] == "AWAITING_APPROVAL"
    assert events[-1]["terminal"] is True


def test_project_messages_never_fabricates_built_with_zero_errors_from_files_alone(db_session, tmp_path: Path, monkeypatch) -> None:
    proj = ProjectORM(
        name="HonestBuildProj",
        target_framework="fastapi",
        status="ACTIVE",
        custom_workspace_path=str(tmp_path / "proj_ws"),
    )
    db_session.add(proj)
    db_session.flush()
    channel_dir = tmp_path / "proj_ws" / "channel-app"
    channel_dir.mkdir(parents=True)
    (channel_dir / "main.py").write_text("print('hi')\n", encoding="utf-8")

    run = WorkflowRunORM(project_id=proj.id, current_phase="DEVELOPMENT", status="RUNNING")
    db_session.add(run)
    db_session.commit()

    res = get_project_messages(proj.id, db=db_session)
    all_texts = " ".join(str(m.get("text", "")) for m in res["messages"])
    assert "built with 0 errors" not in all_texts.lower()

    # Now add a real DEVELOPMENT checkpoint with build_success=False -> must report FAILED honestly
    cp = WorkflowCheckpointORM(
        workflow_run_id=run.id,
        checkpoint_key="DEVELOPMENT",
        state_data=json.dumps({"build_success": False}),
        version=1,
    )
    db_session.add(cp)
    db_session.commit()

    res_failed = get_project_messages(proj.id, db=db_session)
    agent3_msgs = [m for m in res_failed["messages"] if m.get("sender") == "agent3"]
    assert len(agent3_msgs) == 1
    assert "FAILED" in agent3_msgs[0]["text"]
    assert agent3_msgs[0]["buildInfo"]["buildSuccess"] is False
