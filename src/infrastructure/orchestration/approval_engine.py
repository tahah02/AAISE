import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.enums import ApprovalGateType, ApprovalStatus
from src.domain.exceptions import ApprovalStateError
from src.infrastructure.config import settings
from src.infrastructure.db.models import HumanApprovalORM, NotificationORM, WorkflowRunORM
from src.infrastructure.observability import metrics_registry, record_workflow_event

logger = logging.getLogger(__name__)

_SPEC_GATES = frozenset({
    ApprovalGateType.SPECIFICATION.value,
    ApprovalGateType.SPECIFICATION_APPROVAL.value,
    "SPEC_APPROVAL",
})

_DEFAULT_GATES = frozenset({
    ApprovalGateType.MOCK_DEVELOPMENT.value,
    ApprovalGateType.DEVELOPMENT.value,
    ApprovalGateType.QA_VERIFICATION.value,
    ApprovalGateType.SECURITY_AUDIT.value,
    ApprovalGateType.RELEASE_PROMOTION.value,
})


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def get_gate_timeout_hours(gate_type: ApprovalGateType | str) -> float:
    gate_str = (gate_type.value if isinstance(gate_type, ApprovalGateType) else str(gate_type)).strip().upper()
    if gate_str in _SPEC_GATES:
        return max(0.01, float(settings.AAISE_APPROVAL_SPEC_TIMEOUT_HOURS))
    if gate_str in _DEFAULT_GATES:
        return max(0.01, float(settings.AAISE_APPROVAL_DEFAULT_TIMEOUT_HOURS))
    return max(0.01, float(settings.AAISE_APPROVAL_DEFAULT_TIMEOUT_HOURS))


class ApprovalEngine:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _insert_notification_once(
        self,
        *,
        project_id: uuid.UUID,
        workflow_run_id: uuid.UUID,
        approval_id: uuid.UUID,
        event_type: str,
        severity: str,
        title: str,
        message: str,
    ) -> NotificationORM | None:
        nested = self.db.begin_nested()
        try:
            notif = NotificationORM(
                project_id=project_id,
                workflow_run_id=workflow_run_id,
                approval_id=approval_id,
                event_type=event_type,
                severity=severity,
                title=title,
                message=message,
                is_read=False,
            )
            self.db.add(notif)
            self.db.flush()
            nested.commit()
            return notif
        except IntegrityError:
            nested.rollback()
            return None

    def create_approval_request(
        self,
        workflow_run_id: uuid.UUID,
        gate_type: ApprovalGateType | str,
        prompt_text: str,
        *,
        timeout_hours: float | None = None,
    ) -> HumanApprovalORM:
        gate_str = gate_type.value if isinstance(gate_type, ApprovalGateType) else str(gate_type)
        now = datetime.now(UTC)
        hours = float(timeout_hours) if timeout_hours is not None else get_gate_timeout_hours(gate_str)
        expires_at = now + timedelta(hours=max(0.001, hours))

        approval = HumanApprovalORM(
            workflow_run_id=workflow_run_id,
            gate_type=gate_str,
            status=ApprovalStatus.PENDING.value,
            prompt_text=prompt_text,
            requested_at=now,
            expires_at=expires_at,
        )
        self.db.add(approval)
        self.db.flush()

        run = self.db.query(WorkflowRunORM).filter_by(id=workflow_run_id).first()
        if run is not None:
            self._insert_notification_once(
                project_id=run.project_id,
                workflow_run_id=workflow_run_id,
                approval_id=approval.id,
                event_type="APPROVAL_CREATED",
                severity="INFO",
                title=f"Approval Required: {gate_str}",
                message=f"Workflow gate '{gate_str}' is awaiting human review (expires {expires_at.isoformat()}).",
            )
        return approval

    def sweep_stale_approvals(
        self,
        workflow_run_id: uuid.UUID | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Idempotent, concurrency-safe sweep emitting 75% warnings and timeout escalations."""
        now_utc = _ensure_utc(now or datetime.now(UTC))
        warning_ratio = max(0.1, min(float(settings.AAISE_APPROVAL_WARNING_RATIO), 0.99))

        query = self.db.query(HumanApprovalORM).filter(
            HumanApprovalORM.status == ApprovalStatus.PENDING.value,
            HumanApprovalORM.expires_at.is_not(None),
        )
        if workflow_run_id is not None:
            query = query.filter(HumanApprovalORM.workflow_run_id == workflow_run_id)

        pending_approvals = query.all()
        warnings: list[dict[str, Any]] = []
        escalations: list[dict[str, Any]] = []

        for approval in pending_approvals:
            if approval.expires_at is None:
                continue
            requested_utc = _ensure_utc(approval.requested_at)
            expires_utc = _ensure_utc(approval.expires_at)
            run = self.db.query(WorkflowRunORM).filter_by(id=approval.workflow_run_id).first()
            if run is None:
                continue

            if now_utc >= expires_utc:
                res = self.db.execute(
                    update(HumanApprovalORM)
                    .where(
                        HumanApprovalORM.id == approval.id,
                        HumanApprovalORM.status == ApprovalStatus.PENDING.value,
                        HumanApprovalORM.escalated_at.is_(None),
                    )
                    .values(
                        status=ApprovalStatus.ESCALATED.value,
                        escalated_at=now_utc,
                    )
                )
                if getattr(res, "rowcount", 0) == 1:
                    self._insert_notification_once(
                        project_id=run.project_id,
                        workflow_run_id=approval.workflow_run_id,
                        approval_id=approval.id,
                        event_type="APPROVAL_ESCALATED",
                        severity="CRITICAL",
                        title=f"Approval Escalated: {approval.gate_type}",
                        message=(
                            f"Approval gate '{approval.gate_type}' exceeded its SLA deadline "
                            f"({expires_utc.isoformat()}) and has been marked ESCALATED."
                        ),
                    )
                    record_workflow_event(
                        self.db,
                        approval.workflow_run_id,
                        "APPROVAL_ESCALATED",
                        phase=approval.gate_type,
                        payload={
                            "approval_id": str(approval.id),
                            "gate_type": approval.gate_type,
                            "expires_at": expires_utc.isoformat(),
                        },
                    )
                    escalations.append({
                        "approval_id": str(approval.id),
                        "workflow_run_id": str(approval.workflow_run_id),
                        "gate_type": approval.gate_type,
                        "status": ApprovalStatus.ESCALATED.value,
                    })
                continue

            if approval.warning_notified_at is None:
                total_secs = (expires_utc - requested_utc).total_seconds()
                elapsed_secs = (now_utc - requested_utc).total_seconds()
                if total_secs > 0 and (elapsed_secs / total_secs) >= warning_ratio:
                    res = self.db.execute(
                        update(HumanApprovalORM)
                        .where(
                            HumanApprovalORM.id == approval.id,
                            HumanApprovalORM.status == ApprovalStatus.PENDING.value,
                            HumanApprovalORM.warning_notified_at.is_(None),
                        )
                        .values(warning_notified_at=now_utc)
                    )
                    if getattr(res, "rowcount", 0) == 1:
                        remaining_mins = max(1, int((expires_utc - now_utc).total_seconds() // 60))
                        self._insert_notification_once(
                            project_id=run.project_id,
                            workflow_run_id=approval.workflow_run_id,
                            approval_id=approval.id,
                            event_type="APPROVAL_WARNING",
                            severity="WARNING",
                            title=f"Approval SLA Warning: {approval.gate_type}",
                            message=(
                                f"Approval gate '{approval.gate_type}' has crossed {int(warning_ratio * 100)}% of its "
                                f"SLA window (~{remaining_mins} min remaining)."
                            ),
                        )
                        warnings.append({
                            "approval_id": str(approval.id),
                            "workflow_run_id": str(approval.workflow_run_id),
                            "gate_type": approval.gate_type,
                            "remaining_minutes": remaining_mins,
                        })

        self.db.flush()
        return {"warnings": warnings, "escalations": escalations}

    def resolve_approval(
        self,
        approval_id: uuid.UUID,
        approved: bool,
        reviewer_comments: str | None = None,
    ) -> HumanApprovalORM:
        approval = self.db.query(HumanApprovalORM).filter_by(id=approval_id).first()
        if not approval:
            raise ValueError(f"Approval request {approval_id} not found.")

        resolvable = {ApprovalStatus.PENDING.value, ApprovalStatus.ESCALATED.value}
        if approval.status not in resolvable:
            raise ApprovalStateError(str(approval_id), str(approval.status))

        now = datetime.now(UTC)
        approval.status = ApprovalStatus.APPROVED.value if approved else ApprovalStatus.REJECTED.value
        approval.reviewer_comments = reviewer_comments
        approval.resolved_at = now

        wait_seconds = max(0.0, (now - _ensure_utc(approval.requested_at)).total_seconds())
        metrics_registry.observe_histogram(
            "aaise_approval_wait_seconds",
            wait_seconds,
            labels={"gate_type": approval.gate_type},
        )

        self.db.execute(
            update(NotificationORM)
            .where(NotificationORM.approval_id == approval.id, NotificationORM.is_read.is_(False))
            .values(is_read=True)
        )
        self.db.flush()
        return approval
