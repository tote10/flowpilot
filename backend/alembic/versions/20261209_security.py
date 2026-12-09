"""Add identities and assign pre-existing workflows to the installation workspace."""

import sqlalchemy as sa

from alembic import op

revision = "20261209_security"
down_revision = "20261209_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(160), nullable=False),
    )
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
    )
    op.execute(
        "INSERT INTO workspaces (id, name) VALUES ('00000000-0000-0000-0000-000000000001', 'Default workspace')"
    )
    op.create_table(
        "workspace_memberships",
        sa.Column(
            "workspace_id", sa.Uuid, sa.ForeignKey("workspaces.id"), primary_key=True
        ),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role", sa.String(8), nullable=False),
        sa.CheckConstraint(
            "role in ('owner', 'admin', 'editor', 'viewer')", name="ck_membership_role"
        ),
    )
    op.create_index("ix_memberships_user", "workspace_memberships", ["user_id"])
    for table in ("login_sessions", "password_resets"):
        op.create_table(
            table,
            sa.Column("token_hash", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(f"ix_{table}_user", table, ["user_id"])
    op.create_table(
        "workspace_invitations",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "workspace_id", sa.Uuid, sa.ForeignKey("workspaces.id"), nullable=False
        ),
        sa.Column("invited_by", sa.Uuid, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "workspace_api_keys",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "workspace_id", sa.Uuid, sa.ForeignKey("workspaces.id"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_workspace_api_keys_workspace", "workspace_api_keys", ["workspace_id"]
    )
    op.create_table(
        "workspace_credentials",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "workspace_id", sa.Uuid, sa.ForeignKey("workspaces.id"), nullable=False
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_workspace_credentials_workspace", "workspace_credentials", ["workspace_id"]
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("workspace_id", sa.Uuid, sa.ForeignKey("workspaces.id")),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id")),
        sa.Column("api_key_id", sa.Uuid),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.Uuid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_audit_events_workspace_created",
        "audit_events",
        ["workspace_id", "created_at"],
    )
    op.add_column("workflows", sa.Column("workspace_id", sa.Uuid))
    op.execute(
        "UPDATE workflows SET workspace_id = '00000000-0000-0000-0000-000000000001'"
    )
    op.alter_column("workflows", "workspace_id", nullable=False)
    op.create_foreign_key(
        "fk_workflows_workspace", "workflows", "workspaces", ["workspace_id"], ["id"]
    )
    op.create_index("ix_workflows_workspace", "workflows", ["workspace_id"])


def downgrade() -> None:
    # An earlier binary has no tenant enforcement. Refuse to merge tenant data.
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM workspaces WHERE id <> '00000000-0000-0000-0000-000000000001')
            OR EXISTS (SELECT 1 FROM users) THEN
            RAISE EXCEPTION 'Restore a pre-upgrade backup instead of removing tenant security';
          END IF;
        END $$;
    """)
    op.drop_index("ix_workflows_workspace", table_name="workflows")
    op.drop_constraint("fk_workflows_workspace", "workflows", type_="foreignkey")
    op.drop_column("workflows", "workspace_id")
    for table in (
        "audit_events",
        "workspace_credentials",
        "workspace_api_keys",
        "workspace_invitations",
        "password_resets",
        "login_sessions",
        "workspace_memberships",
        "workspaces",
        "users",
    ):
        op.drop_table(table)
