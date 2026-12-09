from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.engine.cron import next_occurrence, parse_cron
from backend.engine.executor import NodeError
from backend.models.workflows import Workflow, WorkflowVersion
from backend.schemas.workflows import SubworkflowConfig


def get_published(session: Session, workflow: Workflow) -> WorkflowVersion | None:
    if workflow.published_version is None:
        return None
    return session.get(WorkflowVersion, (workflow.id, workflow.published_version))


def next_scheduled_run(version: WorkflowVersion, now: datetime) -> datetime | None:
    if version.cron:
        return next_occurrence(
            parse_cron(version.cron), ZoneInfo(version.timezone or "UTC"), now
        )
    if version.schedule_seconds:
        return now + timedelta(seconds=version.schedule_seconds)
    return None


def schedule_settings(version: WorkflowVersion) -> tuple:
    return version.schedule_seconds, version.cron, version.timezone


def publish_version(
    session: Session,
    workflow: Workflow,
    version: WorkflowVersion,
    now: datetime,
) -> None:
    if workflow.published_version == version.number:
        return
    previous = get_published(session, workflow)
    if previous is None or schedule_settings(previous) != schedule_settings(version):
        workflow.next_run_at = next_scheduled_run(version, now)
    workflow.published_version = version.number
    version.published_at = now


def subworkflow_version(
    session: Session,
    workspace_id: UUID,
    config: SubworkflowConfig,
) -> WorkflowVersion:
    version = session.scalar(
        select(WorkflowVersion)
        .join(Workflow)
        .where(
            Workflow.workspace_id == workspace_id,
            Workflow.deleted_at.is_(None),
            WorkflowVersion.workflow_id == config.workflow_id,
            WorkflowVersion.number == config.version,
            WorkflowVersion.published_at.is_not(None),
        )
    )
    if version is None:
        raise NodeError("Published subworkflow version is unavailable")
    if not any(
        node["id"] == config.output_node for node in version.definition["nodes"]
    ):
        raise NodeError("Subworkflow output node is unavailable")
    return version
