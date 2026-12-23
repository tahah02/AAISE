"""add_sse_tickets_table

Revision ID: b8d4e6f0a231
Revises: a7c3d5e9f120
Create Date: 2026-12-23 14:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4e6f0a231"
down_revision: str | Sequence[str] | None = "a7c3d5e9f120"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "sse_tickets" not in existing_tables:
        op.create_table(
            "sse_tickets",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("workflow_run_id", sa.Uuid(), nullable=False),
            sa.Column("project_id", sa.Uuid(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("consumed_at", sa.DateTime(), nullable=True),
            sa.Column("created_date", sa.DateTime(), nullable=False),
            sa.Column("updated_date", sa.DateTime(), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_sse_tickets_user_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["workflow_run_id"], ["workflow_runs.id"], name="fk_sse_tickets_workflow_run_id", ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["project_id"], ["projects.id"], name="fk_sse_tickets_project_id", ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name="uq_sse_tickets_token_hash"),
        )
        op.create_index("ix_sse_tickets_token_hash", "sse_tickets", ["token_hash"], unique=True)
        op.create_index("ix_sse_tickets_user_id", "sse_tickets", ["user_id"], unique=False)
        op.create_index("ix_sse_tickets_workflow_run_id", "sse_tickets", ["workflow_run_id"], unique=False)
        op.create_index("ix_sse_tickets_project_id", "sse_tickets", ["project_id"], unique=False)
        op.create_index("ix_sse_tickets_expires_at", "sse_tickets", ["expires_at"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "sse_tickets" in existing_tables:
        existing_idxs = {idx["name"] for idx in inspector.get_indexes("sse_tickets")}
        for idx_name in (
            "ix_sse_tickets_expires_at",
            "ix_sse_tickets_project_id",
            "ix_sse_tickets_workflow_run_id",
            "ix_sse_tickets_user_id",
            "ix_sse_tickets_token_hash",
        ):
            if idx_name in existing_idxs:
                op.drop_index(idx_name, table_name="sse_tickets")
        op.drop_table("sse_tickets")
