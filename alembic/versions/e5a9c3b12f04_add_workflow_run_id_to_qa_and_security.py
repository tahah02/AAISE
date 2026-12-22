"""add_workflow_run_id_to_qa_and_security

Revision ID: e5a9c3b12f04
Revises: d4f8a2e91b03
Create Date: 2026-12-18 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5a9c3b12f04"
down_revision: Union[str, Sequence[str], None] = "d4f8a2e91b03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for table_name in ("test_runs", "security_scans"):
        cols = {col["name"] for col in inspector.get_columns(table_name)}
        fks = {fk.get("name") for fk in inspector.get_foreign_keys(table_name)}
        fk_name = f"fk_{table_name}_workflow_run_id"
        idx_name = f"ix_{table_name}_workflow_run_id"
        existing_idxs = {idx["name"] for idx in inspector.get_indexes(table_name)}
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            if "workflow_run_id" not in cols:
                batch_op.add_column(sa.Column("workflow_run_id", sa.Uuid(), nullable=True))
            if idx_name not in existing_idxs:
                batch_op.create_index(idx_name, ["workflow_run_id"], unique=False)
            if fk_name not in fks:
                batch_op.create_foreign_key(
                    fk_name,
                    "workflow_runs",
                    ["workflow_run_id"],
                    ["id"],
                    ondelete="SET NULL",
                )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for table_name in ("security_scans", "test_runs"):
        cols = {col["name"] for col in inspector.get_columns(table_name)}
        fks = {fk.get("name") for fk in inspector.get_foreign_keys(table_name)}
        existing_idxs = {idx["name"] for idx in inspector.get_indexes(table_name)}
        fk_name = f"fk_{table_name}_workflow_run_id"
        idx_name = f"ix_{table_name}_workflow_run_id"
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            if fk_name in fks:
                batch_op.drop_constraint(fk_name, type_="foreignkey")
            if idx_name in existing_idxs:
                batch_op.drop_index(idx_name)
            if "workflow_run_id" in cols:
                batch_op.drop_column("workflow_run_id")
