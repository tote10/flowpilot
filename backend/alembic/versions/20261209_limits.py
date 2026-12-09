"""Store cron schedules, time budgets, deadlines, and retention index."""

import sqlalchemy as sa

from alembic import op

revision = "20261209_limits"
down_revision = "20261209_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("workflows", "workflow_versions"):
        op.add_column(table, sa.Column("cron", sa.String(120)))
        op.add_column(table, sa.Column("timezone", sa.String(64)))
    for table in ("workflows", "workflow_versions", "executions"):
        op.add_column(
            table,
            sa.Column(
                "timeout_seconds", sa.Integer, nullable=False, server_default="60"
            ),
        )
        op.alter_column(table, "timeout_seconds", server_default=None)
    op.add_column("executions", sa.Column("deadline_at", sa.DateTime(timezone=True)))
    op.execute(
        "UPDATE executions SET deadline_at = started_at + interval '60 seconds' WHERE status = 'running'"
    )
    op.create_index("ix_executions_finished", "executions", ["finished_at"])


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM workflow_versions WHERE cron IS NOT NULL OR timeout_seconds <> 60)
            OR EXISTS (SELECT 1 FROM executions WHERE timeout_seconds <> 60) THEN
            RAISE EXCEPTION 'Restore a backup instead of discarding workflow runtime settings';
          END IF;
        END $$;
    """)
    op.drop_index("ix_executions_finished", table_name="executions")
    op.drop_column("executions", "deadline_at")
    for table in ("workflows", "workflow_versions", "executions"):
        op.drop_column(table, "timeout_seconds")
    for table in ("workflows", "workflow_versions"):
        op.drop_column(table, "timezone")
        op.drop_column(table, "cron")
