"""Snapshot workflow versions and track idempotent execution requests."""

import sqlalchemy as sa

from alembic import op

revision = "20261209_versions"
down_revision = "20261209_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_versions",
        sa.Column(
            "workflow_id", sa.Uuid, sa.ForeignKey("workflows.id"), primary_key=True
        ),
        sa.Column("number", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("definition", sa.JSON, nullable=False),
        sa.Column("schedule_seconds", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "workflows",
        sa.Column("draft_version", sa.Integer, nullable=False, server_default="1"),
    )
    op.add_column("workflows", sa.Column("published_version", sa.Integer))
    op.add_column("workflows", sa.Column("webhook_signing_secret", sa.LargeBinary))
    op.execute("""
        INSERT INTO workflow_versions (workflow_id, number, name, definition, schedule_seconds, created_at, published_at)
        SELECT id, 1, name, definition, schedule_seconds, updated_at, updated_at FROM workflows
    """)
    op.execute("UPDATE workflows SET published_version = 1")
    op.alter_column("workflows", "draft_version", server_default=None)
    op.add_column("executions", sa.Column("workflow_version", sa.Integer))
    op.add_column("executions", sa.Column("replay_of", sa.Uuid))
    op.add_column("executions", sa.Column("request_key", sa.String(144)))
    op.add_column("executions", sa.Column("request_hash", sa.String(64)))
    op.create_unique_constraint(
        "uq_executions_workflow_request", "executions", ["workflow_id", "request_key"]
    )
    op.create_foreign_key(
        "fk_execution_replay",
        "executions",
        "executions",
        ["replay_of"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM workflows WHERE draft_version <> published_version OR published_version IS NULL)
            OR EXISTS (SELECT 1 FROM workflow_versions WHERE number > 1)
            OR EXISTS (SELECT 1 FROM workflows WHERE webhook_signing_secret IS NOT NULL)
            OR EXISTS (SELECT 1 FROM executions WHERE replay_of IS NOT NULL OR request_key IS NOT NULL OR status = 'cancelled') THEN
            RAISE EXCEPTION 'Restore a backup instead of discarding workflow version and execution history';
          END IF;
        END $$;
    """)
    op.drop_constraint("fk_execution_replay", "executions", type_="foreignkey")
    op.drop_constraint("uq_executions_workflow_request", "executions", type_="unique")
    for column in ("workflow_version", "replay_of", "request_key", "request_hash"):
        op.drop_column("executions", column)
    op.drop_column("workflows", "webhook_signing_secret")
    op.drop_column("workflows", "published_version")
    op.drop_column("workflows", "draft_version")
    op.drop_table("workflow_versions")
