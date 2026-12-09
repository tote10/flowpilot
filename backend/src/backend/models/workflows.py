from datetime import datetime
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.session import Base


class Workflow(Base):
    __tablename__ = "workflows"
    __table_args__ = (
        Index("ix_workflows_next_run_at", "next_run_at"),
        Index("ix_workflows_workspace", "workspace_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", name="fk_workflows_workspace")
    )
    name: Mapped[str] = mapped_column(String(120))
    definition: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    schedule_seconds: Mapped[int | None]
    cron: Mapped[str | None] = mapped_column(String(120))
    timezone: Mapped[str | None] = mapped_column(String(64))
    timeout_seconds: Mapped[int]
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    webhook_hash: Mapped[str | None] = mapped_column(String(64))
    webhook_signing_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    draft_version: Mapped[int]
    published_version: Mapped[int | None]

    @property
    def webhook_enabled(self) -> bool:
        return self.webhook_hash is not None


class WorkflowVersion(Base):
    __tablename__ = "workflow_versions"

    workflow_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflows.id"), primary_key=True
    )
    number: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    definition: Mapped[dict] = mapped_column(JSON)
    schedule_seconds: Mapped[int | None]
    cron: Mapped[str | None] = mapped_column(String(120))
    timezone: Mapped[str | None] = mapped_column(String(64))
    timeout_seconds: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Execution(Base):
    __tablename__ = "executions"
    __table_args__ = (
        Index("ix_executions_workflow_created", "workflow_id", "created_at"),
        Index("ix_executions_dispatch", "status", "dispatch_at"),
        Index("ix_executions_started", "status", "started_at"),
        Index("ix_executions_finished", "finished_at"),
        UniqueConstraint(
            "workflow_id", "request_key", name="uq_executions_workflow_request"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(ForeignKey("workflows.id"))
    definition: Mapped[dict] = mapped_column(JSON)
    trigger: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(9))
    input: Mapped[JsonValue] = mapped_column(JSON, nullable=False)
    steps: Mapped[list[dict]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatch_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timeout_seconds: Mapped[int]
    workflow_version: Mapped[int | None]
    replay_of: Mapped[UUID | None] = mapped_column(
        ForeignKey("executions.id", name="fk_execution_replay", ondelete="SET NULL")
    )
    request_key: Mapped[str | None] = mapped_column(String(144))
    request_hash: Mapped[str | None] = mapped_column(String(64))
