from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d0f6a8b2c453"
down_revision: str | Sequence[str] | None = "c9e5f7a1b342"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "token_budget_ledger",
        sa.Column("scope_key", sa.String(length=120), primary_key=True),
        sa.Column("limit_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("used_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("reserved_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("approved_bonus_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_by", sa.String(length=100), nullable=False, server_default="system"),
        sa.Column("created_date", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="system"),
        sa.Column("updated_date", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # Pre-seed singleton global ledger row for deterministic lock ordering (global -> project)
    op.execute(
        sa.text(
            "INSERT INTO token_budget_ledger (scope_key, limit_tokens, used_tokens, reserved_tokens, approved_bonus_tokens, created_by, updated_by) "
            "VALUES ('global', 0, 0, 0, 0, 'system', 'system')"
        )
    )


def downgrade() -> None:
    op.drop_table("token_budget_ledger")
