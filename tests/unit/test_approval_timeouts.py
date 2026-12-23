import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api.main import create_app
from src.domain.enums import ApprovalGateType, ApprovalStatus
from src.domain.exceptions import ApprovalStateError
from src.infrastructure.db.models import (
    Base,
    NotificationORM,
    ProjectORM,
    WorkflowEventORM,
    WorkflowRunORM,
)
from src.infrastructure.db.session import get_db
from src.infrastructure.observability import metrics_registry
from src.infrastructure.orchestration.approval_engine import ApprovalEngine, get_gate_timeout_hours


def _make_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine)()


def test_explicit_gate_timeout_mapping():
    assert get_gate_timeout_hours(ApprovalGateType.SPECIFICATION) == 24.0
    assert get_gate_timeout_hours(ApprovalGateType.SPECIFICATION_APPROVAL) == 24.0
    assert get_gate_timeout_hours("SPEC_APPROVAL") == 24.0
    assert get_gate_timeout_hours(ApprovalGateType.MOCK_DEVELOPMENT) == 4.0
    assert get_gate_timeout_hours(ApprovalGateType.DEVELOPMENT) == 4.0
    assert get_gate_timeout_hours(ApprovalGateType.QA_VERIFICATION) == 4.0
    assert get_gate_timeout_hours(ApprovalGateType.SECURITY_AUDIT) == 4.0
    assert get_gate_timeout_hours(ApprovalGateType.RELEASE_PROMOTION) == 4.0


def test_approval_lifecycle_idempotent_sweep_escalation_and_auto_read_resolution():
    engine, db = _make_memory_db()
    try:
        proj = ProjectORM(name="SLAProj", target_framework="python")
        db.add(proj)
        db.flush()
        run = WorkflowRunORM(project_id=proj.id, status="AWAITING_APPROVAL", current_phase="DEVELOPMENT")
        db.add(run)
        db.commit()

        approval_engine = ApprovalEngine(db)
        approval = approval_engine.create_approval_request(
            workflow_run_id=run.id,
            gate_type=ApprovalGateType.DEVELOPMENT,
            prompt_text="Review generated code",
        )
        db.commit()

        assert approval.expires_at is not None
        assert (approval.expires_at - approval.requested_at) == timedelta(hours=4)

        # Creation notification persisted once
        notifs = db.query(NotificationORM).filter_by(approval_id=approval.id).all()
        assert [n.event_type for n in notifs] == ["APPROVAL_CREATED"]

        # Sweep at 50% -> no warning, no escalation
        mid = approval.requested_at + timedelta(hours=2)
        res_mid = approval_engine.sweep_stale_approvals(now=mid)
        assert res_mid == {"warnings": [], "escalations": []}

        # Sweep at 80% -> warning fires ONCE; repeated sweep is strictly idempotent
        warn_time = approval.requested_at + timedelta(hours=3, minutes=15)
        res_warn1 = approval_engine.sweep_stale_approvals(now=warn_time)
        db.commit()
        assert len(res_warn1["warnings"]) == 1
        assert res_warn1["escalations"] == []

        res_warn2 = approval_engine.sweep_stale_approvals(now=warn_time + timedelta(minutes=5))
        assert res_warn2 == {"warnings": [], "escalations": []}

        # Sweep after expires_at -> escalates ONCE, logs WorkflowEventORM, no duplicates on re-sweep
        esc_time = approval.expires_at + timedelta(minutes=1)
        res_esc1 = approval_engine.sweep_stale_approvals(now=esc_time)
        db.commit()
        assert len(res_esc1["escalations"]) == 1
        assert res_esc1["escalations"][0]["status"] == ApprovalStatus.ESCALATED.value

        res_esc2 = approval_engine.sweep_stale_approvals(now=esc_time + timedelta(minutes=10))
        assert res_esc2 == {"warnings": [], "escalations": []}

        db.refresh(approval)
        assert approval.status == ApprovalStatus.ESCALATED.value
        assert approval.escalated_at is not None

        notifs_after = db.query(NotificationORM).filter_by(approval_id=approval.id).all()
        assert sorted(n.event_type for n in notifs_after) == [
            "APPROVAL_CREATED",
            "APPROVAL_ESCALATED",
            "APPROVAL_WARNING",
        ]

        events = db.query(WorkflowEventORM).filter_by(workflow_run_id=run.id, event_type="APPROVAL_ESCALATED").all()
        assert len(events) == 1

        # Resolving ESCALATED approval succeeds, marks all notifications read, and records wait metric
        resolved = approval_engine.resolve_approval(approval.id, approved=True, reviewer_comments="Reviewed late")
        db.commit()
        assert resolved.status == ApprovalStatus.APPROVED.value
        assert db.query(NotificationORM).filter_by(approval_id=approval.id, is_read=False).count() == 0
        assert "aaise_approval_wait_seconds_count" in metrics_registry.render_prometheus()
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_notification_apis_status_sweep_and_sse_escalation_events():
    engine, db = _make_memory_db()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    try:
        proj = ProjectORM(name="NotifAPIProj", target_framework="python")
        db.add(proj)
        db.flush()
        run = WorkflowRunORM(project_id=proj.id, status="AWAITING_APPROVAL", current_phase="SPEC_APPROVAL")
        db.add(run)
        db.commit()

        ae = ApprovalEngine(db)
        approval = ae.create_approval_request(run.id, ApprovalGateType.SPECIFICATION_APPROVAL, "Approve TDD")
        # Force approval into expired state so SSE / API sweeps trigger immediately
        approval.requested_at = datetime.now(UTC) - timedelta(hours=25)
        approval.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()

        # 1. SSE stream triggers sweep and emits approval_escalated event
        with client.stream("GET", f"/api/v1/workflow/{run.id}/stream?poll_interval=0.05&max_seconds=2") as resp:
            assert resp.status_code == 200
            raw_sse = "".join(resp.iter_text())

        sse_events = [
            json.loads(line.removeprefix("data: ").strip())
            for line in raw_sse.splitlines()
            if line.startswith("data: ")
        ]
        event_names = [e.get("event") for e in sse_events]
        assert "approval_escalated" in event_names

        # 2. Workflow status endpoint reflects ESCALATED approval
        st_resp = client.get(f"/api/v1/workflow/{run.id}/status")
        assert st_resp.status_code == 200
        st_data = st_resp.json()
        assert st_data["active_approvals"][0]["status"] == "ESCALATED"

        # 3. Notifications list & mark-as-read APIs
        list_resp = client.get(f"/api/v1/workflow/notifications?project_id={proj.id}&unread_only=true")
        assert list_resp.status_code == 200
        payload = list_resp.json()
        assert payload["unread_count"] == 2  # APPROVAL_CREATED + APPROVAL_ESCALATED
        first_id = payload["notifications"][0]["id"]

        read_resp = client.post(f"/api/v1/workflow/notifications/{first_id}/read")
        assert read_resp.status_code == 200
        assert read_resp.json()["is_read"] is True

        list_resp2 = client.get(f"/api/v1/workflow/notifications?project_id={proj.id}&unread_only=true")
        assert list_resp2.json()["unread_count"] == 1
    finally:
        app.dependency_overrides.clear()
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_alembic_migration_roundtrip_for_approval_timeouts_and_notifications(tmp_path: Path):
    db_file = tmp_path / "alembic_step221.db"
    alembic_cmd = [sys.executable, "-m", "alembic"]
    full_env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file.as_posix()}"}

    up1 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up1.returncode == 0, f"upgrade head failed: {up1.stdout}\n{up1.stderr}"

    conn = sqlite3.connect(db_file)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(human_approvals)").fetchall()}
        assert {"expires_at", "warning_notified_at", "escalated_at"}.issubset(cols)
        notif_cols = {row[1] for row in conn.execute("PRAGMA table_info(notifications)").fetchall()}
        assert {"id", "project_id", "workflow_run_id", "approval_id", "event_type", "is_read"}.issubset(notif_cols)
        fks = conn.execute("PRAGMA foreign_key_list(notifications)").fetchall()
        fk_tables = {row[2] for row in fks}
        assert {"projects", "workflow_runs", "human_approvals"}.issubset(fk_tables)
    finally:
        conn.close()

    down = subprocess.run([*alembic_cmd, "downgrade", "-1"], env=full_env, capture_output=True, text=True, check=False)
    assert down.returncode == 0, f"downgrade -1 failed: {down.stdout}\n{down.stderr}"

    up2 = subprocess.run([*alembic_cmd, "upgrade", "head"], env=full_env, capture_output=True, text=True, check=False)
    assert up2.returncode == 0, f"re-upgrade head failed: {up2.stdout}\n{up2.stderr}"


def test_resolve_approval_guard_blocks_duplicate_finalization_and_maps_to_409_and_404():
    engine, db = _make_memory_db()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    try:
        proj = ProjectORM(name="GuardProj", target_framework="python")
        db.add(proj)
        db.flush()
        run = WorkflowRunORM(project_id=proj.id, status="AWAITING_APPROVAL", current_phase="DEVELOPMENT")
        db.add(run)
        db.commit()

        ae = ApprovalEngine(db)

        # 1. PENDING -> APPROVED succeeds
        a_pending = ae.create_approval_request(run.id, ApprovalGateType.DEVELOPMENT, "Approve code")
        db.commit()
        resolved_a = ae.resolve_approval(a_pending.id, approved=True, reviewer_comments="LGTM")
        db.commit()
        assert resolved_a.status == ApprovalStatus.APPROVED.value
        orig_resolved_at = resolved_a.resolved_at
        orig_comments = resolved_a.reviewer_comments

        before_metric = metrics_registry.render_prometheus()

        # 2. APPROVED -> anything raises ApprovalStateError and preserves fields & metrics
        with pytest.raises(ApprovalStateError) as exc_info:
            ae.resolve_approval(a_pending.id, approved=False, reviewer_comments="Changed mind")
        assert exc_info.value.current_status == ApprovalStatus.APPROVED.value
        db.refresh(a_pending)
        assert a_pending.status == ApprovalStatus.APPROVED.value
        assert a_pending.resolved_at == orig_resolved_at
        assert a_pending.reviewer_comments == orig_comments
        assert metrics_registry.render_prometheus() == before_metric

        # API returns HTTP 409 Conflict for already-APPROVED
        resp_409_approved = client.post(
            "/api/v1/workflow/approval/resolve",
            json={"approval_id": str(a_pending.id), "approved": False, "comments": "Try again"},
        )
        assert resp_409_approved.status_code == 409

        # 3. ESCALATED -> REJECTED succeeds, then REJECTED -> anything returns 409 & raises error
        a_esc = ae.create_approval_request(run.id, ApprovalGateType.QA_VERIFICATION, "Approve QA")
        a_esc.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        ae.sweep_stale_approvals(workflow_run_id=run.id)
        db.commit()
        db.refresh(a_esc)
        assert a_esc.status == ApprovalStatus.ESCALATED.value

        resolved_esc = ae.resolve_approval(a_esc.id, approved=False, reviewer_comments="Needs fixes")
        db.commit()
        assert resolved_esc.status == ApprovalStatus.REJECTED.value

        before_metric_rej = metrics_registry.render_prometheus()
        with pytest.raises(ApprovalStateError):
            ae.resolve_approval(a_esc.id, approved=True, reviewer_comments="Override reject")
        assert metrics_registry.render_prometheus() == before_metric_rej

        resp_409_rejected = client.post(
            "/api/v1/workflow/approval/resolve",
            json={"approval_id": str(a_esc.id), "approved": True, "comments": "Override"},
        )
        assert resp_409_rejected.status_code == 409

        # 4. Missing approval -> HTTP 404 Not Found
        resp_404 = client.post(
            "/api/v1/workflow/approval/resolve",
            json={"approval_id": str(uuid.uuid4()), "approved": True},
        )
        assert resp_404.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()
        Base.metadata.drop_all(bind=engine)
