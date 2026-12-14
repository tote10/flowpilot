import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from time import monotonic
from typing import BinaryIO
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.engine.executor import NodeError, execute
from backend.integrations.http import request_http
from backend.models.security import Workspace
from backend.models.workflows import Execution, Workflow, WorkflowVersion
from backend.schemas.workflows import (
    Definition,
    HttpConfig,
    Step,
    SubworkflowConfig,
    TriggerSource,
)
from backend.services.connectors import run_connector
from backend.services.files import purge_expired_files
from backend.services.versions import (
    get_published,
    next_scheduled_run,
    subworkflow_version,
)

DELIVERY_LEASE = timedelta(seconds=30)
logger = logging.getLogger(__name__)


def enqueue(
    session: Session,
    workflow: Workflow,
    source: TriggerSource,
    payload: JsonValue,
    now: datetime | None = None,
    *,
    version: WorkflowVersion | None = None,
    replay: Execution | None = None,
    request_key: str | None = None,
    request_hash: str | None = None,
) -> Execution:
    now = now if now is not None else datetime.now(UTC)
    execution = Execution(
        workflow_id=workflow.id,
        definition=replay.definition
        if replay
        else (version.definition if version else workflow.definition),
        workflow_version=replay.workflow_version
        if replay
        else (version.number if version else workflow.draft_version),
        replay_of=replay.id if replay else None,
        timeout_seconds=replay.timeout_seconds
        if replay
        else (version.timeout_seconds if version else workflow.timeout_seconds),
        request_key=request_key,
        request_hash=request_hash,
        trigger=source,
        status="queued",
        input=payload,
        created_at=now,
        dispatch_at=now,
    )
    session.add(execution)
    return execution


def collect_pending(
    session: Session,
    now: datetime,
    retention_days: int | None = None,
) -> list[UUID]:
    due = session.scalars(
        select(Workflow)
        .where(Workflow.next_run_at <= now, Workflow.deleted_at.is_(None))
        .order_by(Workflow.next_run_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    for workflow in due:
        published = get_published(session, workflow)
        if published is None or (
            published.schedule_seconds is None and published.cron is None
        ):
            workflow.next_run_at = None
            continue
        enqueue(
            session,
            workflow,
            "schedule",
            {"scheduled_for": workflow.next_run_at.isoformat()},
            now,
            version=published,
        )
        workflow.next_run_at = next_scheduled_run(published, now)

    session.execute(
        update(Execution)
        .where(
            Execution.status == "running",
            Execution.deadline_at < now - timedelta(seconds=30),
        )
        .values(
            status="failed",
            error="Worker stopped before recording completion",
            finished_at=now,
        )
    )
    purge_expired_files(session, now)
    if retention_days is not None:
        expired = (
            select(Execution.id)
            .where(
                Execution.status.in_(("succeeded", "failed", "cancelled")),
                Execution.finished_at < now - timedelta(days=retention_days),
            )
            .order_by(Execution.finished_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
        session.execute(delete(Execution).where(Execution.id.in_(expired)))
    queued = list(
        session.scalars(
            select(Execution)
            .where(Execution.status == "queued", Execution.dispatch_at <= now)
            .order_by(Execution.dispatch_at, Execution.id)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
    )
    for execution in queued:
        execution.dispatch_at = now + DELIVERY_LEASE
    ids = [execution.id for execution in queued]
    session.commit()
    return ids


def run_execution(
    session: Session,
    execution_id: UUID,
    origins: list[str],
    private_origins: tuple[str, ...] = (),
    *,
    settings: Settings | None = None,
) -> None:
    candidate = session.execute(
        select(Execution.timeout_seconds, Workflow.workspace_id)
        .join(Workflow)
        .where(Execution.id == execution_id, Execution.status == "queued")
    ).one_or_none()
    if candidate is None:
        return
    timeout_seconds, workspace_id = candidate
    session.get(Workspace, workspace_id, with_for_update=True)
    running = session.scalar(
        select(func.count())
        .select_from(Execution)
        .join(Workflow)
        .where(Workflow.workspace_id == workspace_id, Execution.status == "running")
    )
    max_running = settings.workspace_concurrency if settings else 4
    if running is not None and running >= max_running:
        return
    now = datetime.now(UTC)
    claimed = session.scalar(
        update(Execution)
        .where(Execution.id == execution_id, Execution.status == "queued")
        .values(
            status="running",
            started_at=now,
            deadline_at=now + timedelta(seconds=timeout_seconds),
        )
        .returning(Execution.id)
    )
    session.commit()
    if claimed is None:
        return
    execution = session.get(Execution, claimed)
    assert execution is not None
    steps: list[dict] = []

    def record(step: Step) -> None:
        steps.append(step.model_dump(mode="json"))
        session.execute(
            update(Execution)
            .where(Execution.id == execution_id, Execution.status == "running")
            .values(steps=list(steps))
        )
        session.commit()

    bind = session.get_bind()

    def is_cancelled() -> bool:
        with Session(bind) as check_session:
            state = check_session.scalar(
                select(Execution.status).where(Execution.id == execution_id)
            )
        return state != "running"

    last_progress = 0.0
    last_phase = ""

    def progress(phase: str, count: int, total: int | None) -> None:
        nonlocal last_progress, last_phase
        now = monotonic()
        if phase == last_phase and now - last_progress < 0.5:
            return
        last_progress, last_phase = now, phase
        status = Step(
            node_id="dataset-progress",
            status="running",
            attempts=1,
            output={"phase": phase, "records": count, "total": total},
        )
        with Session(bind) as update_session:
            update_session.execute(
                update(Execution)
                .where(Execution.id == execution_id, Execution.status == "running")
                .values(steps=[*steps, status.model_dump(mode="json")])
            )
            update_session.commit()

    def before_stream_commit() -> None:
        if (
            session.scalar(
                select(Execution.status)
                .where(Execution.id == execution_id)
                .with_for_update()
            )
            != "running"
        ):
            raise NodeError("Dataset processing was cancelled")

    remaining_steps = 200

    def consume_step() -> None:
        nonlocal remaining_steps
        remaining_steps -= 1
        if remaining_steps < 0:
            raise NodeError("Execution exceeded the combined 200-step limit")

    def run_definition(
        definition: Definition,
        payload: JsonValue,
        persist: Callable[[Step], None],
        deadline: float,
        lineage: tuple[UUID, ...],
    ) -> str | None:
        http = partial(
            request_http,
            origins=origins,
            deadline=deadline,
            private_origins=private_origins,
        )

        def authorized_http(
            config: HttpConfig, params: JsonValue, url: str, token: str | None
        ) -> JsonValue:
            return http(config, params, url, bearer_token=token)

        def form_http(url: str, fields: dict[str, str]) -> JsonValue:
            return http(HttpConfig(url=url, method="POST"), None, url, form=fields)

        def probe_http(url: str) -> JsonValue:
            return http(HttpConfig(url=url, method="GET"), None, url, status_only=True)

        def binary_http(url: str, stream: BinaryIO) -> JsonValue:
            return http(HttpConfig(url=url, method="POST"), None, url, binary=stream)

        connector = partial(
            run_connector,
            db=session,
            workspace_id=workspace_id,
            key=settings.credential_key_bytes if settings else None,
            deadline=deadline,
            http=http,
            smtp_host=settings.smtp_host if settings else None,
            smtp_port=settings.smtp_port if settings else 465,
            postgres=settings.postgres_connector if settings else None,
            mysql=settings.mysql_connector if settings else None,
            authorized_http=authorized_http,
            form_http=form_http,
            probe_http=probe_http,
            ocr_endpoint=settings.ocr_endpoint if settings else None,
            settings=settings,
            binary_http=binary_http,
            cancelled=is_cancelled,
            progress=progress,
            before_stream_commit=before_stream_commit,
        )

        def invoke_subworkflow(
            config: SubworkflowConfig, input_value: JsonValue
        ) -> JsonValue:
            if config.workflow_id in lineage or len(lineage) >= 4:
                raise NodeError("Subworkflow cycle or maximum call depth reached")
            version = subworkflow_version(session, workspace_id, config)
            child = Definition.model_validate(version.definition)
            child_deadline = min(deadline, monotonic() + version.timeout_seconds)
            session.commit()
            results: dict[str, Step] = {}

            def capture(step: Step) -> None:
                results[step.node_id] = step

            error = run_definition(
                child,
                input_value,
                capture,
                child_deadline,
                (*lineage, config.workflow_id),
            )
            if error is not None:
                raise NodeError(f"Subworkflow failed: {error}")
            result = results.get(config.output_node)
            if result is None or result.status not in {"succeeded", "handled"}:
                raise NodeError("Subworkflow did not produce the configured output")
            return result.output

        return execute(
            definition,
            payload,
            http,
            persist,
            deadline,
            is_cancelled=is_cancelled,
            integration=connector,
            subworkflow=invoke_subworkflow,
            consume_step=consume_step,
        )

    try:
        definition = Definition.model_validate(execution.definition)
        payload = execution.input
        workflow_id = execution.workflow_id
        session.commit()
        error = run_definition(
            definition, payload, record, monotonic() + timeout_seconds, (workflow_id,)
        )
    except NodeError as exc:
        session.rollback()
        error = str(exc)
    except Exception as exc:  # noqa: BLE001 - persist an opaque failure at the worker boundary
        session.rollback()
        logger.error(
            "execution_failed_unexpectedly id=%s error_type=%s",
            execution_id,
            type(exc).__name__,
        )
        error = "Execution interrupted by an internal error"

    session.execute(
        update(Execution)
        .where(Execution.id == execution_id, Execution.status == "running")
        .values(
            status="failed" if error is not None else "succeeded",
            error=error,
            finished_at=datetime.now(UTC),
        )
    )
    session.commit()
