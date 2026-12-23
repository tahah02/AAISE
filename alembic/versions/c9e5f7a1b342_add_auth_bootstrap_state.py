"""add_auth_bootstrap_state

Revision ID: c9e5f7a1b342
Revises: b8d4e6f0a231
Create Date: 2026-12-23 14:25:00.000000

"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "c9e5f7a1b342"
down_revision: str | Sequence[str] | None = "b8d4e6f0a231"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "auth_bootstrap_state" not in existing_tables:
        op.create_table(
            "auth_bootstrap_state",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("admin_user_id", sa.Uuid(), nullable=True),
            sa.Column("bootstrapped_at", sa.DateTime(), nullable=True),
            sa.Column("created_date", sa.DateTime(), nullable=False),
            sa.Column("updated_date", sa.DateTime(), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.CheckConstraint("id = 1", name="ck_auth_bootstrap_singleton"),
            sa.ForeignKeyConstraint(
                ["admin_user_id"], ["users.id"], name="fk_auth_bootstrap_admin_user_id", ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )

    # Pre-seed singleton row id=1 so concurrent workers can lock it atomically
    existing_row = bind.execute(sa.text("SELECT id FROM auth_bootstrap_state WHERE id = 1")).fetchone()
    if existing_row is None:
        now = datetime.now(UTC)
        bind.execute(
            sa.text(
                "INSERT INTO auth_bootstrap_state "
                "(id, admin_user_id, bootstrapped_at, created_date, updated_date, created_by, updated_by) "
                "VALUES (1, NULL, NULL, :now, :now, 'system', 'system')"
            ),
            {"now": now},
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "auth_bootstrap_state" in set(inspector.get_table_names()):
        op.drop_table("auth_bootstrap_state")
