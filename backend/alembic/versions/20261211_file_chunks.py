"""Store binary uploads in bounded chunks alongside legacy files."""

import sqlalchemy as sa

from alembic import op

revision = "20261211_file_chunks"
down_revision = "20261210_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_files",
        sa.Column("chunked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "workspace_file_chunks",
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("workspace_files.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM workspace_files WHERE chunked) THEN
            RAISE EXCEPTION 'Restore a backup instead of discarding binary uploads';
          END IF;
        END $$;
    """)
    op.drop_table("workspace_file_chunks")
    op.drop_column("workspace_files", "chunked")
