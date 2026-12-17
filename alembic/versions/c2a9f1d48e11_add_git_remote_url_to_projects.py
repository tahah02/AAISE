"""add_git_remote_url_to_projects

Revision ID: c2a9f1d48e11
Revises: b10e66e27a04
Create Date: 2026-12-11 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2a9f1d48e11"
down_revision: Union[str, Sequence[str], None] = "b10e66e27a04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("projects")}
    if "git_remote_url" not in existing_cols:
        with op.batch_alter_table("projects", schema=None) as batch_op:
            batch_op.add_column(sa.Column("git_remote_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("projects")}
    if "git_remote_url" in existing_cols:
        with op.batch_alter_table("projects", schema=None) as batch_op:
            batch_op.drop_column("git_remote_url")
