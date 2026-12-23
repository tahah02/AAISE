"""add_approval_timeouts_and_notifications

Revision ID: f6b2c4d8e910
Revises: e5a9c3b12f04
Create Date: 2026-12-23 12:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6b2c4d8e910"
down_revision: str | Sequence[str] | None = "e5a9c3b12f04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    approval_cols = {col["name"] for col in inspector.get_columns("human_approvals")}
    with op.batch_alter_table("human_approvals", schema=None) as batch_op:
        if "expires_at" not in approval_cols:
            batch_op.add_column(sa.Column("expires_at", sa.DateTime(), nullable=True))
        if "warning_notified_at" not in approval_cols:
            batch_op.add_column(sa.Column("warning_notified_at", sa.DateTime(), nullable=True))
        if "escalated_at" not in approval_cols:
            batch_op.add_column(sa.Column("escalated_at", sa.DateTime(), nullable=True))

    existing_tables = set(inspector.get_table_names())
    if "notifications" not in existing_tables:
        op.create_table(
            "notifications",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("project_id", sa.Uuid(), nullable=False),
            sa.Column("workflow_run_id", sa.Uuid(), nullable=False),
            sa.Column("approval_id", sa.Uuid(), nullable=False),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("severity", sa.String(length=32), nullable=False, server_default="INFO"),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_date", sa.DateTime(), nullable=False),
            sa.Column("updated_date", sa.DateTime(), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=False, server_default="SYSTEM"),
            sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="SYSTEM"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_notifications_project_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["workflow_run_id"], ["workflow_runs.id"], name="fk_notifications_workflow_run_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["approval_id"], ["human_approvals.id"], name="fk_notifications_approval_id", ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("approval_id", "event_type", name="uq_notification_approval_event"),
        )
        op.create_index("ix_notifications_project_id", "notifications", ["project_id"], unique=False)
        op.create_index("ix_notifications_workflow_run_id", "notifications", ["workflow_run_id"], unique=False)
        op.create_index("ix_notifications_approval_id", "notifications", ["approval_id"], unique=False)
        op.create_index("ix_notifications_is_read", "notifications", ["is_read"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "notifications" in existing_tables:
        existing_idxs = {idx["name"] for idx in inspector.get_indexes("notifications")}
        for idx_name in (
            "ix_notifications_is_read",
            "ix_notifications_approval_id",
            "ix_notifications_workflow_run_id",
            "ix_notifications_project_id",
        ):
            if idx_name in existing_idxs:
                op.drop_index(idx_name, table_name="notifications")
        op.drop_table("notifications")

    approval_cols = {col["name"] for col in inspector.get_columns("human_approvals")}
    with op.batch_alter_table("human_approvals", schema=None) as batch_op:
        for col_name in ("escalated_at", "warning_notified_at", "expires_at"):
            if col_name in approval_cols:
                batch_op.drop_column(col_name)
