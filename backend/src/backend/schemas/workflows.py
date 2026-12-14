from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

MAX_WORKFLOW_SECONDS = 180

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
TriggerSource = Literal["manual", "webhook", "schedule", "replay"]
ExecutionStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Position(StrictModel):
    x: float
    y: float


class NodeBase(StrictModel):
    id: NodeId
    label: str = Field(min_length=1, max_length=100)
    position: Position


class TriggerNode(NodeBase):
    type: Literal["trigger"]
    config: StrictModel


class TransformConfig(StrictModel):
    value: JsonValue


class TransformNode(NodeBase):
    type: Literal["transform"]
    config: TransformConfig


class ConditionConfig(StrictModel):
    left: JsonValue
    right: JsonValue
    operator: Literal["eq", "ne", "gt", "ge", "lt", "le"]


class ConditionNode(NodeBase):
    type: Literal["condition"]
    config: ConditionConfig


class HttpConfig(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    body: JsonValue = None
    retries: int = Field(default=0, ge=0, le=3)
    on_error: Literal["stop", "output"] = "stop"


class HttpNode(NodeBase):
    type: Literal["http"]
    config: HttpConfig


class ForEachConfig(StrictModel):
    items: JsonValue
    value: JsonValue
    limit: int = Field(default=100, ge=1, le=100)


class ForEachNode(NodeBase):
    type: Literal["for_each"]
    config: ForEachConfig


class SubworkflowConfig(StrictModel):
    workflow_id: UUID
    version: int = Field(ge=1)
    output_node: NodeId
    input: JsonValue = None


class SubworkflowNode(NodeBase):
    type: Literal["subworkflow"]
    config: SubworkflowConfig


class IntegrationConfig(StrictModel):
    connector: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")
    params: dict[str, JsonValue]
    credential_id: UUID | None = None
    retries: int = Field(default=0, ge=0, le=3)
    on_error: Literal["stop", "output"] = "stop"


class IntegrationNode(NodeBase):
    type: Literal["integration"]
    config: IntegrationConfig


Node = Annotated[
    TriggerNode
    | TransformNode
    | ConditionNode
    | HttpNode
    | IntegrationNode
    | ForEachNode
    | SubworkflowNode,
    Field(discriminator="type"),
]


class Edge(StrictModel):
    source: NodeId
    target: NodeId
    branch: Literal["true", "false"] | None = None


class Definition(StrictModel):
    nodes: list[Node] = Field(min_length=1, max_length=50)
    edges: list[Edge] = Field(max_length=250)
    parallelism: int = Field(default=1, ge=1, le=4)


class WorkflowWrite(StrictModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    definition: Definition
    schedule_seconds: int | None = Field(default=None, ge=60, le=2592000)
    cron: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    timeout_seconds: int = Field(default=60, ge=1, le=MAX_WORKFLOW_SECONDS)


class WorkflowRead(WorkflowWrite):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    webhook_enabled: bool
    draft_version: int
    published_version: int | None
    created_at: datetime
    updated_at: datetime


class VersionRead(WorkflowWrite):
    model_config = ConfigDict(from_attributes=True)

    number: int
    created_at: datetime
    published_at: datetime | None


class RunRequest(StrictModel):
    input: JsonValue = None


class Step(StrictModel):
    node_id: NodeId
    status: Literal["succeeded", "failed", "skipped", "handled", "running"]
    attempts: int
    output: JsonValue = None
    error: str | None = None


class ExecutionRead(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: UUID
    workflow_version: int | None
    replay_of: UUID | None
    timeout_seconds: int
    trigger: TriggerSource
    status: ExecutionStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    input: JsonValue
    steps: list[Step]
    error: str | None


class WebhookSecret(StrictModel):
    token: str
