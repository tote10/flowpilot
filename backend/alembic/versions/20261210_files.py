"""Add bounded workspace file storage."""

import sqlalchemy as sa

from alembic import op

revision = "20261210_files"
down_revision = "20261209_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False
        ),
        sa.Column("filename", sa.String(120), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_workspace_files_workspace_created",
        "workspace_files",
        ["workspace_id", "created_at"],
    )
    op.create_index("ix_workspace_files_expires", "workspace_files", ["expires_at"])


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM workspace_files) THEN
            RAISE EXCEPTION 'Restore a backup instead of discarding workspace files';
          END IF;
        END $$;
    """)
    op.drop_table("workspace_files")
