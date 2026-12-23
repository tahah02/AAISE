import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.orchestration.orchestrator_service import reconcile_orphaned_workflow_runs
from src.infrastructure.db.models import (
    Base,
    ConversationORM,
    MessageORM,
    ProjectORM,
    WorkflowEventORM,
    WorkflowRunORM,
)


def _make_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_reconcile_orphaned_workflow_runs_marks_stale_running_failed_and_preserves_approvals():
    db = _make_db()
    try:
        project = ProjectORM(name="OrphanTest", target_framework="python")
        db.add(project)
        db.flush()
        conv = ConversationORM(project_id=project.id, title="Main")
        db.add(conv)
        db.flush()

        stale_run = WorkflowRunORM(project_id=project.id, status="RUNNING", current_phase="DEVELOPMENT")
        live_run = WorkflowRunORM(project_id=project.id, status="RUNNING", current_phase="SPECIFICATION")
        waiting_run = WorkflowRunORM(project_id=project.id, status="WAITING_FOR_APPROVAL", current_phase="SPEC_APPROVAL")
        awaiting_run = WorkflowRunORM(project_id=project.id, status="AWAITING_APPROVAL", current_phase="SPEC_APPROVAL")
        done_run = WorkflowRunORM(project_id=project.id, status="COMPLETED", current_phase="COMPLETED")
        db.add_all([stale_run, live_run, waiting_run, awaiting_run, done_run])
        db.commit()

        count = reconcile_orphaned_workflow_runs(db, active_run_ids={live_run.id})
        assert count == 1

        db.refresh(stale_run)
        db.refresh(live_run)
        db.refresh(waiting_run)
        db.refresh(awaiting_run)
        db.refresh(done_run)

        assert stale_run.status == "FAILED"
        assert stale_run.completed_at is not None
        assert live_run.status == "RUNNING"
        assert waiting_run.status == "WAITING_FOR_APPROVAL"
        assert awaiting_run.status == "AWAITING_APPROVAL"
        assert done_run.status == "COMPLETED"

        events = db.query(WorkflowEventORM).filter_by(workflow_run_id=stale_run.id).all()
        assert len(events) == 1
        assert events[0].event_type == "WORKFLOW_INTERRUPTED"

        msgs = db.query(MessageORM).filter_by(conversation_id=conv.id).all()
        assert len(msgs) == 1
        assert "interrupted" in msgs[0].content.lower()

        # Idempotent on second call (excluding live_run)
        assert reconcile_orphaned_workflow_runs(db, active_run_ids={live_run.id}) == 0
        # Once live_run also loses its worker, it gets reconciled too
        assert reconcile_orphaned_workflow_runs(db, active_run_ids=set()) == 1
        db.refresh(live_run)
        assert live_run.status == "FAILED"
        assert uuid.UUID(str(live_run.id)) == live_run.id
    finally:
        db.close()
