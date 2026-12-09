"""Persist workflows and executions."""

import sqlalchemy as sa

from alembic import op

revision = "20261209_workflows"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("definition", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("schedule_seconds", sa.Integer),
        sa.Column("next_run_at", sa.DateTime(timezone=True)),
        sa.Column("webhook_hash", sa.String(64)),
    )
    op.create_index("ix_workflows_next_run_at", "workflows", ["next_run_at"])
    op.create_table(
        "executions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "workflow_id", sa.Uuid, sa.ForeignKey("workflows.id"), nullable=False
        ),
        sa.Column("definition", sa.JSON, nullable=False),
        sa.Column("trigger", sa.String(8), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("input", sa.JSON, nullable=False),
        sa.Column("steps", sa.JSON, nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("dispatch_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_executions_workflow_created", "executions", ["workflow_id", "created_at"]
    )
    op.create_index("ix_executions_dispatch", "executions", ["status", "dispatch_at"])
    op.create_index("ix_executions_started", "executions", ["status", "started_at"])


def downgrade() -> None:
    op.drop_table("executions")
    op.drop_table("workflows")
