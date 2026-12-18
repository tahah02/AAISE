"""add_release_evidence_and_custom_workspace

Revision ID: d4f8a2e91b03
Revises: c2a9f1d48e11
Create Date: 2026-12-18 18:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4f8a2e91b03"
down_revision: Union[str, Sequence[str], None] = "c2a9f1d48e11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    project_cols = {col["name"] for col in inspector.get_columns("projects")}
    if "custom_workspace_path" not in project_cols:
        with op.batch_alter_table("projects", schema=None) as batch_op:
            batch_op.add_column(sa.Column("custom_workspace_path", sa.String(length=500), nullable=True))

    manifest_cols = {col["name"] for col in inspector.get_columns("git_release_manifests")}
    with op.batch_alter_table("git_release_manifests", schema=None) as batch_op:
        if "build_status" not in manifest_cols:
            batch_op.add_column(
                sa.Column("build_status", sa.String(length=50), nullable=False, server_default="NOT_RUN")
            )
        if "build_evidence" not in manifest_cols:
            batch_op.add_column(sa.Column("build_evidence", sa.Text(), nullable=True))
        if "qa_status" not in manifest_cols:
            batch_op.add_column(
                sa.Column("qa_status", sa.String(length=50), nullable=False, server_default="NOT_RUN")
            )
        if "qa_bypass_reason" not in manifest_cols:
            batch_op.add_column(sa.Column("qa_bypass_reason", sa.String(length=500), nullable=True))
        if "security_status" not in manifest_cols:
            batch_op.add_column(
                sa.Column("security_status", sa.String(length=50), nullable=False, server_default="NOT_RUN")
            )
        if "security_bypass_reason" not in manifest_cols:
            batch_op.add_column(sa.Column("security_bypass_reason", sa.String(length=500), nullable=True))
        if "approved_by" not in manifest_cols:
            batch_op.add_column(sa.Column("approved_by", sa.String(length=200), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    manifest_cols = {col["name"] for col in inspector.get_columns("git_release_manifests")}
    with op.batch_alter_table("git_release_manifests", schema=None) as batch_op:
        for col_name in (
            "approved_by",
            "security_bypass_reason",
            "security_status",
            "qa_bypass_reason",
            "qa_status",
            "build_evidence",
            "build_status",
        ):
            if col_name in manifest_cols:
                batch_op.drop_column(col_name)

    project_cols = {col["name"] for col in inspector.get_columns("projects")}
    if "custom_workspace_path" in project_cols:
        with op.batch_alter_table("projects", schema=None) as batch_op:
            batch_op.drop_column("custom_workspace_path")
