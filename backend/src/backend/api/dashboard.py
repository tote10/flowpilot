from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from backend.api.access import (
    Access,
    Database,
    Principal,
    SignedIn,
    workflow_read,
    workspace_access,
)
from backend.models.files import WorkspaceFile
from backend.models.workflows import Execution, Workflow, WorkflowVersion
from backend.schemas.workflows import ExecutionStatus, StrictModel, TriggerSource

router = APIRouter(tags=["dashboard"])
Read = Annotated[Access, Depends(workflow_read)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


class Page[T](StrictModel):
    items: list[T]
    limit: int
    offset: int
    has_more: bool


class WorkflowSummary(StrictModel):
    id: UUID
    name: str
    updated_at: datetime
    draft_version: int
    published_version: int | None
    next_run_at: datetime | None
    last_execution_status: ExecutionStatus | None
    last_execution_id: UUID | None


class ExecutionSummary(StrictModel):
    id: UUID
    workflow_id: UUID
    workflow_name: str
    status: ExecutionStatus
    trigger: TriggerSource
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ScheduleSummary(StrictModel):
    id: UUID
    name: str
    next_run_at: datetime
    published_version: int
    schedule_seconds: int | None
    cron: str | None
    timezone: str | None


class WorkspaceStats(StrictModel):
    workflows: int
    scheduled_workflows: int
    stored_files: int
    stored_bytes: int
    executions: dict[str, int]


@router.get("/workflows/summaries", response_model=Page[WorkflowSummary])
def workflow_summaries(
    db: Database,
    access: Read,
    limit: Limit = 25,
    offset: Offset = 0,
    q: Annotated[str | None, Query(max_length=120)] = None,
    state: Literal["published", "unpublished", "scheduled"] | None = None,
    sort: Literal["updated", "name"] = "updated",
) -> dict:
    latest = (
        select(Execution.id)
        .where(Execution.workflow_id == Workflow.id)
        .order_by(Execution.created_at.desc(), Execution.id)
        .limit(1)
        .correlate(Workflow)
        .scalar_subquery()
    )
    query = (
        select(
            Workflow.id,
            Workflow.name,
            Workflow.updated_at,
            Workflow.draft_version,
            Workflow.published_version,
            Workflow.next_run_at,
            Execution.status.label("last_execution_status"),
            Execution.id.label("last_execution_id"),
        )
        .select_from(Workflow)
        .outerjoin(Execution, Execution.id == latest)
        .where(
            Workflow.workspace_id == access.workspace_id, Workflow.deleted_at.is_(None)
        )
    )
    if q:
        query = query.where(
            func.lower(Workflow.name).contains(q.strip().lower(), autoescape=True)
        )
    if state == "scheduled":
        query = query.where(Workflow.next_run_at.is_not(None))
    elif state == "published":
        query = query.where(Workflow.published_version.is_not(None))
    elif state == "unpublished":
        query = query.where(Workflow.published_version.is_(None))
    order = func.lower(Workflow.name) if sort == "name" else Workflow.updated_at.desc()
    rows = (
        db.execute(query.order_by(order, Workflow.id).offset(offset).limit(limit + 1))
        .mappings()
        .all()
    )
    return {
        "items": rows[:limit],
        "limit": limit,
        "offset": offset,
        "has_more": len(rows) > limit,
    }


@router.get("/executions", response_model=Page[ExecutionSummary])
def execution_summaries(
    db: Database,
    access: Read,
    limit: Limit = 25,
    offset: Offset = 0,
    status: ExecutionStatus | None = None,
    trigger: TriggerSource | None = None,
    workflow_id: UUID | None = None,
) -> dict:
    query = (
        select(
            Execution.id,
            Execution.workflow_id,
            Workflow.name.label("workflow_name"),
            Execution.status,
            Execution.trigger,
            Execution.created_at,
            Execution.started_at,
            Execution.finished_at,
        )
        .join(Workflow)
        .where(Workflow.workspace_id == access.workspace_id)
    )
    if status is not None:
        query = query.where(Execution.status == status)
    if trigger is not None:
        query = query.where(Execution.trigger == trigger)
    if workflow_id is not None:
        query = query.where(Execution.workflow_id == workflow_id)
    rows = (
        db.execute(
            query.order_by(Execution.created_at.desc(), Execution.id)
            .offset(offset)
            .limit(limit + 1)
        )
        .mappings()
        .all()
    )
    return {
        "items": rows[:limit],
        "limit": limit,
        "offset": offset,
        "has_more": len(rows) > limit,
    }


@router.get("/schedules", response_model=Page[ScheduleSummary])
def schedules(
    db: Database, access: Read, limit: Limit = 25, offset: Offset = 0
) -> dict:
    query = (
        select(
            Workflow.id,
            WorkflowVersion.name,
            Workflow.next_run_at,
            Workflow.published_version,
            WorkflowVersion.schedule_seconds,
            WorkflowVersion.cron,
            WorkflowVersion.timezone,
        )
        .join(
            WorkflowVersion,
            (WorkflowVersion.workflow_id == Workflow.id)
            & (WorkflowVersion.number == Workflow.published_version),
        )
        .where(
            Workflow.workspace_id == access.workspace_id,
            Workflow.deleted_at.is_(None),
            Workflow.next_run_at.is_not(None),
        )
    )
    rows = (
        db.execute(
            query.order_by(Workflow.next_run_at, Workflow.id)
            .offset(offset)
            .limit(limit + 1)
        )
        .mappings()
        .all()
    )
    return {
        "items": rows[:limit],
        "limit": limit,
        "offset": offset,
        "has_more": len(rows) > limit,
    }


@router.get("/workspaces/{workspace_id}/stats", response_model=WorkspaceStats)
def workspace_stats(workspace_id: UUID, user: SignedIn, db: Database) -> WorkspaceStats:
    workspace_access(db, Principal(user.id), workspace_id)
    workflows, scheduled = db.execute(
        select(
            func.count(),
            func.count(Workflow.next_run_at),
        ).where(Workflow.workspace_id == workspace_id, Workflow.deleted_at.is_(None))
    ).one()
    files, size = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(WorkspaceFile.size), 0),
        ).where(
            WorkspaceFile.workspace_id == workspace_id,
            WorkspaceFile.expires_at > datetime.now(UTC),
        )
    ).one()
    statuses = dict.fromkeys(
        ("queued", "running", "succeeded", "failed", "cancelled"), 0
    )
    statuses.update(
        db.execute(
            select(
                Execution.status,
                func.count(),
            )
            .join(Workflow)
            .where(Workflow.workspace_id == workspace_id)
            .group_by(Execution.status)
        ).all()
    )
    return WorkspaceStats(
        workflows=workflows,
        scheduled_workflows=scheduled,
        stored_files=files,
        stored_bytes=size,
        executions=statuses,
    )
