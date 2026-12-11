import json
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
from hmac import digest as hmac_digest
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.exceptions import InvalidTag
from fastapi import (
    APIRouter,
    Body,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.access import (
    Access,
    Database,
    audit,
    throttle,
    throttle_ip,
    workflow_read,
    workflow_run,
    workflow_write,
)
from backend.core.security import decrypt, encrypt, webhook_context
from backend.engine.cron import next_occurrence, parse_cron
from backend.engine.executor import NodeError
from backend.engine.graph import plan_graph
from backend.engine.json_data import json_size
from backend.integrations.registry import CONNECTORS
from backend.models.workflows import Execution, Workflow, WorkflowVersion
from backend.schemas.workflows import (
    ExecutionRead,
    RunRequest,
    VersionRead,
    WebhookSecret,
    WorkflowRead,
    WorkflowWrite,
)
from backend.services.connectors import get_credential
from backend.services.executions import enqueue
from backend.services.versions import (
    get_published,
    publish_version,
    subworkflow_version,
)

router = APIRouter(tags=["workflows"])
Read = Annotated[Access, Depends(workflow_read)]
Write = Annotated[Access, Depends(workflow_write)]
Run = Annotated[Access, Depends(workflow_run)]


def find_workflow(
    session: Session,
    workflow_id: UUID,
    workspace_id: UUID | None,
    *,
    lock: bool = False,
) -> Workflow:
    query = select(Workflow).where(
        Workflow.id == workflow_id, Workflow.deleted_at.is_(None)
    )
    if workspace_id is not None:
        query = query.where(Workflow.workspace_id == workspace_id)
    workflow = session.scalar(query.with_for_update() if lock else query)
    if workflow is None:
        raise HTTPException(404, "Workflow not found")
    return workflow


def save_workflow(
    session: Session,
    workflow: Workflow,
    data: WorkflowWrite,
    access: Access,
    action: str,
    *,
    publish: bool = True,
) -> Workflow:
    definition = data.definition.model_dump(mode="json", exclude_unset=True)
    try:
        json_size(definition)
        plan_graph(data.definition)
        for node in data.definition.nodes:
            if node.type == "subworkflow":
                if node.config.workflow_id == workflow.id:
                    raise NodeError("A workflow cannot call itself")
                subworkflow_version(session, access.workspace_id, node.config)
            if node.type == "integration":
                connector = CONNECTORS.get(node.config.connector)
                if connector is None:
                    raise NodeError("Unknown connector")
                get_credential(
                    session, access.workspace_id, node.config, connector.credential_kind
                )
    except (ValueError, NodeError) as exc:
        raise HTTPException(422, str(exc)) from None
    now = datetime.now(UTC)
    workflow.name = data.name
    workflow.definition = definition
    workflow.updated_at = now
    cron = data.cron
    timezone = data.timezone
    if (
        workflow.id
        and "cron" not in data.model_fields_set
        and data.schedule_seconds is None
    ):
        cron, timezone = workflow.cron, workflow.timezone
    if cron is not None:
        if data.schedule_seconds is not None:
            raise HTTPException(422, "Choose either an interval or a cron schedule")
        timezone = timezone or "UTC"
        try:
            next_occurrence(parse_cron(cron), ZoneInfo(timezone), now)
        except (ValueError, ZoneInfoNotFoundError):
            raise HTTPException(
                422, "Invalid cron schedule or IANA time zone"
            ) from None
    elif timezone is not None:
        raise HTTPException(422, "A time zone requires a cron schedule")
    workflow.schedule_seconds = data.schedule_seconds
    workflow.cron = cron
    workflow.timezone = timezone
    if not workflow.id or "timeout_seconds" in data.model_fields_set:
        workflow.timeout_seconds = data.timeout_seconds
    workflow.draft_version = workflow.draft_version + 1 if workflow.id else 1
    session.add(workflow)
    session.flush()
    version = WorkflowVersion(
        workflow_id=workflow.id,
        number=workflow.draft_version,
        name=workflow.name,
        definition=definition,
        schedule_seconds=data.schedule_seconds,
        cron=workflow.cron,
        timezone=workflow.timezone,
        timeout_seconds=workflow.timeout_seconds,
        created_at=now,
    )
    session.add(version)
    if publish:
        publish_version(session, workflow, version, now)
    audit(session, action, access.principal, access.workspace_id, workflow.id)
    session.commit()
    return workflow


@router.get(
    "/workflows", response_model=list[WorkflowRead], response_model_exclude_unset=True
)
def list_workflows(session: Database, access: Read) -> list[Workflow]:
    return list(
        session.scalars(
            select(Workflow)
            .where(
                Workflow.deleted_at.is_(None),
                Workflow.workspace_id == access.workspace_id,
            )
            .order_by(Workflow.updated_at.desc(), Workflow.id)
        )
    )


@router.post(
    "/workflows",
    response_model=WorkflowRead,
    response_model_exclude_unset=True,
    status_code=201,
)
def create_workflow(data: WorkflowWrite, session: Database, access: Write) -> Workflow:
    return save_workflow(
        session,
        Workflow(created_at=datetime.now(UTC), workspace_id=access.workspace_id),
        data,
        access,
        "workflow.created",
    )


@router.get(
    "/workflows/{workflow_id}",
    response_model=WorkflowRead,
    response_model_exclude_unset=True,
)
def read_workflow(workflow_id: UUID, session: Database, access: Read) -> Workflow:
    return find_workflow(session, workflow_id, access.workspace_id)


@router.put(
    "/workflows/{workflow_id}",
    response_model=WorkflowRead,
    response_model_exclude_unset=True,
)
def update_workflow(
    workflow_id: UUID, data: WorkflowWrite, session: Database, access: Write
) -> Workflow:
    return save_workflow(
        session,
        find_workflow(session, workflow_id, access.workspace_id, lock=True),
        data,
        access,
        "workflow.updated",
    )


@router.put(
    "/workflows/{workflow_id}/draft",
    response_model=WorkflowRead,
    response_model_exclude_unset=True,
)
def save_draft(
    workflow_id: UUID,
    data: WorkflowWrite,
    session: Database,
    access: Write,
    expected_version: Annotated[int | None, Query(ge=1)] = None,
) -> Workflow:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    if expected_version is not None and workflow.draft_version != expected_version:
        raise HTTPException(409, "The workflow draft changed. Reload before saving.")
    return save_workflow(
        session, workflow, data, access, "workflow.draft_saved", publish=False
    )


@router.post(
    "/workflows/{workflow_id}/publish",
    response_model=WorkflowRead,
    response_model_exclude_unset=True,
)
def publish_draft(
    workflow_id: UUID,
    session: Database,
    access: Write,
    expected_version: Annotated[int | None, Query(ge=1)] = None,
) -> Workflow:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    if expected_version is not None and workflow.draft_version != expected_version:
        raise HTTPException(
            409, "The workflow draft changed. Reload before publishing."
        )
    version = session.get(WorkflowVersion, (workflow.id, workflow.draft_version))
    assert version is not None
    if workflow.published_version != version.number:
        now = datetime.now(UTC)
        publish_version(session, workflow, version, now)
        workflow.updated_at = now
        audit(
            session,
            "workflow.published",
            access.principal,
            access.workspace_id,
            workflow.id,
        )
        session.commit()
    return workflow


@router.get(
    "/workflows/{workflow_id}/versions",
    response_model=list[VersionRead],
    response_model_exclude_unset=True,
)
def list_versions(
    workflow_id: UUID,
    session: Database,
    access: Read,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowVersion]:
    find_workflow(session, workflow_id, access.workspace_id)
    return list(
        session.scalars(
            select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id == workflow_id)
            .order_by(WorkflowVersion.number.desc())
            .limit(limit)
            .offset(offset)
        )
    )


@router.delete("/workflows/{workflow_id}", status_code=204)
def delete_workflow(workflow_id: UUID, session: Database, access: Write) -> None:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    audit(
        session, "workflow.deleted", access.principal, access.workspace_id, workflow.id
    )
    workflow.deleted_at = datetime.now(UTC)
    workflow.next_run_at = None
    workflow.webhook_hash = None
    workflow.webhook_signing_secret = None
    session.commit()


def require_json(payload: JsonValue) -> None:
    try:
        json_size(payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_.:-]+$",
    ),
]


def previous_request(
    session: Session, workflow_id: UUID, request_key: str, request_hash: str
) -> Execution | None:
    execution = session.scalar(
        select(Execution).where(
            Execution.workflow_id == workflow_id, Execution.request_key == request_key
        )
    )
    if execution is not None and execution.request_hash != request_hash:
        raise HTTPException(409, "The idempotency key was used with different input")
    return execution


def payload_digest(payload: JsonValue) -> str:
    return sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@router.post(
    "/workflows/{workflow_id}/run", response_model=ExecutionRead, status_code=202
)
def run_workflow(
    workflow_id: UUID,
    session: Database,
    data: RunRequest,
    access: Run,
    key: IdempotencyKey = None,
) -> Execution:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    require_json(data.input)
    request_hash = payload_digest(data.input) if key else None
    request_key = f"manual:{key}" if key else None
    if request_key is not None and request_hash is not None:
        existing = previous_request(session, workflow.id, request_key, request_hash)
        if existing is not None:
            return existing
    execution = enqueue(
        session,
        workflow,
        "manual",
        data.input,
        request_key=request_key,
        request_hash=request_hash,
    )
    session.flush()
    audit(
        session, "execution.queued", access.principal, access.workspace_id, execution.id
    )
    session.commit()
    return execution


@router.get("/workflows/{workflow_id}/executions", response_model=list[ExecutionRead])
def list_executions(
    workflow_id: UUID,
    session: Database,
    access: Read,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Execution]:
    if (
        session.scalar(
            select(Workflow.id).where(
                Workflow.id == workflow_id, Workflow.workspace_id == access.workspace_id
            )
        )
        is None
    ):
        raise HTTPException(404, "Workflow not found")
    return list(
        session.scalars(
            select(Execution)
            .where(Execution.workflow_id == workflow_id)
            .order_by(Execution.created_at.desc(), Execution.id)
            .limit(limit)
            .offset(offset)
        )
    )


def find_execution(
    execution_id: UUID,
    session: Session,
    workspace_id: UUID,
    *,
    lock: bool = False,
) -> Execution:
    query = (
        select(Execution)
        .join(Workflow)
        .where(Execution.id == execution_id, Workflow.workspace_id == workspace_id)
    )
    execution = session.scalar(query.with_for_update(of=Execution) if lock else query)
    if execution is None:
        raise HTTPException(404, "Execution not found")
    return execution


@router.get("/executions/{execution_id}", response_model=ExecutionRead)
def read_execution(execution_id: UUID, session: Database, access: Read) -> Execution:
    return find_execution(execution_id, session, access.workspace_id)


@router.post("/executions/{execution_id}/cancel", response_model=ExecutionRead)
def cancel_execution(execution_id: UUID, session: Database, access: Run) -> Execution:
    execution = find_execution(execution_id, session, access.workspace_id, lock=True)
    if execution.status == "cancelled":
        return execution
    if execution.status not in {"queued", "running"}:
        raise HTTPException(409, "Only queued or running executions may be cancelled")
    execution.status = "cancelled"
    execution.finished_at = datetime.now(UTC)
    audit(
        session,
        "execution.cancelled",
        access.principal,
        access.workspace_id,
        execution.id,
    )
    session.commit()
    return execution


@router.post(
    "/executions/{execution_id}/replay", response_model=ExecutionRead, status_code=202
)
def replay_execution(
    execution_id: UUID,
    session: Database,
    access: Run,
    key: IdempotencyKey = None,
) -> Execution:
    original = find_execution(execution_id, session, access.workspace_id)
    workflow = find_workflow(
        session, original.workflow_id, access.workspace_id, lock=True
    )
    if original.status in {"queued", "running"}:
        raise HTTPException(409, "Only finished executions may be replayed")
    request_key = f"replay:{key}" if key else None
    request_hash = payload_digest(str(original.id)) if key else None
    if request_key is not None and request_hash is not None:
        existing = previous_request(session, workflow.id, request_key, request_hash)
        if existing is not None:
            return existing
    execution = enqueue(
        session,
        workflow,
        "replay",
        original.input,
        replay=original,
        request_key=request_key,
        request_hash=request_hash,
    )
    session.flush()
    audit(
        session,
        "execution.replayed",
        access.principal,
        access.workspace_id,
        execution.id,
    )
    session.commit()
    return execution


@router.post("/workflows/{workflow_id}/webhook", response_model=WebhookSecret)
def rotate_webhook(
    workflow_id: UUID,
    session: Database,
    response: Response,
    access: Write,
    request: Request,
    mode: Literal["token", "signed"] = "token",
) -> WebhookSecret:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    token = token_urlsafe(32)
    audit(
        session, "webhook.rotated", access.principal, access.workspace_id, workflow.id
    )
    if mode == "signed":
        key = request.app.state.settings.credential_key_bytes
        if key is None:
            raise HTTPException(
                503, "Configure the installation credential encryption key"
            )
        workflow.webhook_signing_secret = encrypt(
            token.encode(), key, webhook_context(workflow.workspace_id, workflow.id)
        )
    else:
        workflow.webhook_signing_secret = None
    workflow.webhook_hash = sha256(token.encode()).hexdigest()
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return WebhookSecret(token=token)


@router.delete("/workflows/{workflow_id}/webhook", status_code=204)
def disable_webhook(workflow_id: UUID, session: Database, access: Write) -> None:
    workflow = find_workflow(session, workflow_id, access.workspace_id, lock=True)
    audit(
        session, "webhook.disabled", access.principal, access.workspace_id, workflow.id
    )
    workflow.webhook_hash = None
    workflow.webhook_signing_secret = None
    session.commit()


async def raw_webhook_body(request: Request) -> bytes:
    return await request.body()


def verify_signed_webhook(
    workflow: Workflow,
    request: Request,
    signed_secret: bytes,
    raw: bytes,
    timestamp: str | None,
    delivery: str | None,
    signature: str | None,
) -> None:
    if (
        timestamp is None
        or delivery is None
        or signature is None
        or abs(datetime.now(UTC).timestamp() - int(timestamp)) > 300
    ):
        raise HTTPException(401, "Invalid or expired webhook signature")
    key = request.app.state.settings.credential_key_bytes
    if key is None:
        raise HTTPException(503, "Webhook signing key unavailable")
    try:
        secret = decrypt(
            signed_secret, key, webhook_context(workflow.workspace_id, workflow.id)
        )
    except InvalidTag:
        raise HTTPException(503, "Webhook signing key unavailable") from None
    signed = f"{timestamp}.{delivery}.".encode() + raw
    expected = hmac_digest(secret, signed, "sha256").hex()
    if not compare_digest(expected, signature):
        raise HTTPException(401, "Invalid or expired webhook signature")


@router.post("/webhooks/{workflow_id}", response_model=ExecutionRead, status_code=202)
def webhook(
    workflow_id: UUID,
    session: Database,
    request: Request,
    raw: Annotated[bytes, Depends(raw_webhook_body)],
    token: Annotated[
        str | None, Header(alias="X-Webhook-Token", max_length=128)
    ] = None,
    payload: Annotated[JsonValue, Body()] = None,
    timestamp: Annotated[
        str | None, Header(alias="X-Webhook-Timestamp", pattern=r"^[0-9]{10}$")
    ] = None,
    delivery: Annotated[
        str | None,
        Header(
            alias="X-Webhook-Delivery", max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$"
        ),
    ] = None,
    signature: Annotated[
        str | None, Header(alias="X-Webhook-Signature", pattern=r"^[a-f0-9]{64}$")
    ] = None,
) -> Execution:
    throttle_ip(request, "webhook-ip", 300, 60)
    workflow = find_workflow(session, workflow_id, None, lock=True)
    if not workflow.webhook_hash:
        raise HTTPException(404, "Webhook not found")
    if workflow.webhook_signing_secret:
        verify_signed_webhook(
            workflow,
            request,
            workflow.webhook_signing_secret,
            raw,
            timestamp,
            delivery,
            signature,
        )
    elif token is None or not compare_digest(
        sha256(token.encode()).hexdigest(), workflow.webhook_hash
    ):
        raise HTTPException(401, "Invalid webhook token")
    throttle(request, "webhook-workflow", str(workflow.id), 60, 60)
    require_json(payload)
    published = get_published(session, workflow)
    if published is None:
        raise HTTPException(409, "The workflow has no published version")
    request_key = f"webhook:{delivery}" if delivery else None
    request_hash = sha256(raw).hexdigest() if delivery else None
    if request_key is not None and request_hash is not None:
        existing = previous_request(session, workflow.id, request_key, request_hash)
        if existing is not None:
            return existing
    execution = enqueue(
        session,
        workflow,
        "webhook",
        payload,
        version=published,
        request_key=request_key,
        request_hash=request_hash,
    )
    session.flush()
    audit(
        session,
        "webhook.invoked",
        workspace_id=workflow.workspace_id,
        resource_id=execution.id,
    )
    session.commit()
    return execution
