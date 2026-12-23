"""add_auth_rbac_and_notification_recipient

Revision ID: a7c3d5e9f120
Revises: f6b2c4d8e910
Create Date: 2026-12-23 13:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3d5e9f120"
down_revision: str | Sequence[str] | None = "f6b2c4d8e910"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("username", sa.String(length=100), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="VIEWER"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_date", sa.DateTime(), nullable=False),
            sa.Column("updated_date", sa.DateTime(), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("username", name="uq_users_username"),
            sa.UniqueConstraint("email", name="uq_users_email"),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=True)
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if "project_members" not in existing_tables:
        op.create_table(
            "project_members",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("project_id", sa.Uuid(), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="DEVELOPER"),
            sa.Column("created_date", sa.DateTime(), nullable=False),
            sa.Column("updated_date", sa.DateTime(), nullable=False),
            sa.Column("created_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("updated_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_project_members_project_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_project_members_user_id", ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
        )
        op.create_index("ix_project_members_project_id", "project_members", ["project_id"], unique=False)
        op.create_index("ix_project_members_user_id", "project_members", ["user_id"], unique=False)

    proj_cols = {col["name"] for col in inspector.get_columns("projects")}
    proj_fks = {fk.get("name") for fk in inspector.get_foreign_keys("projects")}
    proj_idxs = {idx["name"] for idx in inspector.get_indexes("projects")}
    with op.batch_alter_table("projects", schema=None) as batch_op:
        if "owner_id" not in proj_cols:
            batch_op.add_column(sa.Column("owner_id", sa.Uuid(), nullable=True))
        if "ix_projects_owner_id" not in proj_idxs:
            batch_op.create_index("ix_projects_owner_id", ["owner_id"], unique=False)
        if "fk_projects_owner_id" not in proj_fks:
            batch_op.create_foreign_key("fk_projects_owner_id", "users", ["owner_id"], ["id"], ondelete="SET NULL")

    notif_cols = {col["name"] for col in inspector.get_columns("notifications")}
    notif_fks = {fk.get("name") for fk in inspector.get_foreign_keys("notifications")}
    notif_idxs = {idx["name"] for idx in inspector.get_indexes("notifications")}
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        if "recipient_user_id" not in notif_cols:
            batch_op.add_column(sa.Column("recipient_user_id", sa.Uuid(), nullable=True))
        if "ix_notifications_recipient_user_id" not in notif_idxs:
            batch_op.create_index("ix_notifications_recipient_user_id", ["recipient_user_id"], unique=False)
        if "fk_notifications_recipient_user_id" not in notif_fks:
            batch_op.create_foreign_key(
                "fk_notifications_recipient_user_id", "users", ["recipient_user_id"], ["id"], ondelete="SET NULL"
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "notifications" in existing_tables:
        notif_cols = {col["name"] for col in inspector.get_columns("notifications")}
        notif_fks = {fk.get("name") for fk in inspector.get_foreign_keys("notifications")}
        notif_idxs = {idx["name"] for idx in inspector.get_indexes("notifications")}
        with op.batch_alter_table("notifications", schema=None) as batch_op:
            if "fk_notifications_recipient_user_id" in notif_fks:
                batch_op.drop_constraint("fk_notifications_recipient_user_id", type_="foreignkey")
            if "ix_notifications_recipient_user_id" in notif_idxs:
                batch_op.drop_index("ix_notifications_recipient_user_id")
            if "recipient_user_id" in notif_cols:
                batch_op.drop_column("recipient_user_id")

    if "projects" in existing_tables:
        proj_cols = {col["name"] for col in inspector.get_columns("projects")}
        proj_fks = {fk.get("name") for fk in inspector.get_foreign_keys("projects")}
        proj_idxs = {idx["name"] for idx in inspector.get_indexes("projects")}
        with op.batch_alter_table("projects", schema=None) as batch_op:
            if "fk_projects_owner_id" in proj_fks:
                batch_op.drop_constraint("fk_projects_owner_id", type_="foreignkey")
            if "ix_projects_owner_id" in proj_idxs:
                batch_op.drop_index("ix_projects_owner_id")
            if "owner_id" in proj_cols:
                batch_op.drop_column("owner_id")

    if "project_members" in existing_tables:
        pm_idxs = {idx["name"] for idx in inspector.get_indexes("project_members")}
        for idx_name in ("ix_project_members_user_id", "ix_project_members_project_id"):
            if idx_name in pm_idxs:
                op.drop_index(idx_name, table_name="project_members")
        op.drop_table("project_members")

    if "users" in existing_tables:
        u_idxs = {idx["name"] for idx in inspector.get_indexes("users")}
        for idx_name in ("ix_users_email", "ix_users_username"):
            if idx_name in u_idxs:
                op.drop_index(idx_name, table_name="users")
        op.drop_table("users")
