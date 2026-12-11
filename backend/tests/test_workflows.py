from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from conftest import WORKSPACE_HEADER, bootstrap
from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.models.workflows import Execution, Workflow
from backend.services.executions import collect_pending, run_execution


def node(node_id: str, node_type: str, config: dict | None = None) -> dict:
    return {
        "id": node_id,
        "type": node_type,
        "label": node_id,
        "position": {"x": 0, "y": 0},
        "config": config or {},
    }


def edge(source: str, target: str, branch: str | None = None) -> dict:
    return {"source": source, "target": target, "branch": branch}


def workflow() -> dict:
    return {
        "name": "Check order",
        "definition": {
            "nodes": [
                node("start", "trigger"),
                node(
                    "check",
                    "condition",
                    {"left": "{{input.ready}}", "right": True, "operator": "eq"},
                ),
                node("yes", "transform", {"value": {"id": "{{start.id}}"}}),
                node("no", "transform", {"value": "pending"}),
                node("done", "transform", {"value": "{{start.ready}}"}),
            ],
            "edges": [
                edge("start", "check"),
                edge("check", "yes", "true"),
                edge("check", "no", "false"),
                edge("yes", "done"),
                edge("no", "done"),
            ],
        },
    }


@pytest.fixture
def client_db(security_client):
    client, engine = security_client
    bootstrap(client)
    client.headers.update(WORKSPACE_HEADER)
    return client, engine


def test_workflow_crud_manual_execution_snapshot_and_history(client_db):
    client, engine = client_db
    data = workflow()
    created = client.post("/api/v1/workflows", json=data)
    assert created.status_code == 201, created.text
    workflow_id = created.json()["id"]
    path = f"/api/v1/workflows/{workflow_id}"
    assert client.get(path).json()["name"] == "Check order"
    assert client.get("/api/v1/workflows").json()[0]["id"] == workflow_id

    response = client.post(f"{path}/run", json={"input": {"ready": True, "id": 17}})
    assert response.status_code == 202, response.text
    execution_id = UUID(response.json()["id"])
    assert response.json()["status"] == "queued"

    data["name"] = "Edited"
    data["definition"]["nodes"][2]["config"] = {"value": "edited"}
    updated = client.put(path, json=data)
    assert updated.status_code == 200, updated.text
    assert client.get(path).json()["name"] == "Edited"
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
    assert client.get("/api/v1/workflows").json() == []
    assert client.post(f"{path}/run", json={}).status_code == 404

    with Session(engine) as session:
        now = datetime.now(UTC)
        assert collect_pending(session, now) == [execution_id]
        assert collect_pending(session, now) == []
        run_execution(session, execution_id, [])
        run_execution(session, execution_id, [])

    history = client.get(f"{path}/executions").json()
    result = client.get(f"/api/v1/executions/{execution_id}").json()
    assert history == [result]
    assert result["status"] == "succeeded"
    steps = {step["node_id"]: step for step in result["steps"]}
    assert steps["yes"]["output"] == {"id": 17}
    assert steps["no"]["status"] == "skipped"
    assert steps["done"]["output"] is True


@pytest.mark.parametrize("bad_edge", [edge("missing", "done"), edge("done", "check")])
def test_invalid_graph_is_rejected(client_db, bad_edge):
    client, _ = client_db
    data = workflow()
    data["definition"]["edges"].append(bad_edge)
    response = client.post("/api/v1/workflows", json=data)
    assert response.status_code == 422
    assert client.get("/api/v1/workflows").json() == []


def test_webhook_secret_and_schedule(client_db):
    client, engine = client_db
    created = client.post(
        "/api/v1/workflows", json={**workflow(), "schedule_seconds": 60}
    )
    workflow_id = created.json()["id"]
    management = f"/api/v1/workflows/{workflow_id}/webhook"
    endpoint = f"/api/v1/webhooks/{workflow_id}"
    assert client.post(endpoint, json={}).status_code == 404
    old = client.post(management).json()["token"]
    token = client.post(management).json()["token"]
    assert (
        client.post(endpoint, headers={"X-Webhook-Token": old}, json={}).status_code
        == 401
    )
    response = client.post(
        endpoint, headers={"X-Webhook-Token": token}, json={"ready": 1}
    )
    assert response.status_code == 202, response.text
    webhook_id = UUID(response.json()["id"])
    assert response.json()["trigger"] == "webhook"
    assert client.get(f"/api/v1/workflows/{workflow_id}").json()["webhook_enabled"]
    assert client.delete(management).status_code == 204
    assert (
        client.post(endpoint, headers={"X-Webhook-Token": token}, json={}).status_code
        == 404
    )

    with Session(engine) as session:
        now = datetime.now(UTC)
        session.execute(
            update(Workflow)
            .where(Workflow.id == UUID(workflow_id))
            .values(next_run_at=now - timedelta(seconds=1))
        )
        session.commit()
        pending = collect_pending(session, now)
        assert len(pending) == 2
        assert collect_pending(session, now) == []
        scheduled_id = next(item for item in pending if item != webhook_id)
        assert session.get(Execution, scheduled_id).trigger == "schedule"
        run_execution(session, scheduled_id, [])
        run_execution(session, webhook_id, [])

    scheduled = client.get(f"/api/v1/executions/{scheduled_id}").json()
    assert scheduled["status"] == "failed"
    assert "Missing reference" in scheduled["error"]
    assert scheduled["steps"][-1]["status"] == "failed"
    hooked = client.get(f"/api/v1/executions/{webhook_id}").json()
    assert hooked["steps"][1]["output"] is False
    assert (
        next(step for step in hooked["steps"] if step["node_id"] == "no")["output"]
        == "pending"
    )


def test_rejects_unlisted_http_origin_and_exposes_step_error(client_db):
    client, engine = client_db
    data = workflow()
    data["definition"] = {
        "nodes": [
            node("start", "trigger"),
            node(
                "send",
                "http",
                {"url": "https://example.com", "method": "POST", "retries": 3},
            ),
        ],
        "edges": [edge("start", "send")],
    }
    created = client.post("/api/v1/workflows", json=data)
    assert created.status_code == 201, created.text
    assert "body" not in created.json()["definition"]["nodes"][1]["config"]
    workflow_id = created.json()["id"]
    response = client.post(f"/api/v1/workflows/{workflow_id}/run", json={})
    execution_id = UUID(response.json()["id"])
    with Session(engine) as session:
        run_execution(session, execution_id, [])

    result = client.get(f"/api/v1/executions/{execution_id}").json()
    assert result["status"] == "failed"
    assert result["steps"][1]["attempts"] == 1
    assert result["steps"][1]["error"] == "HTTP origin is not allowed"


def test_request_validation_does_not_echo_token(client_db):
    client, _ = client_db
    workflow_id = client.post("/api/v1/workflows", json=workflow()).json()["id"]
    token = "private-token" * 20
    response = client.post(
        f"/api/v1/webhooks/{workflow_id}", headers={"X-Webhook-Token": token}, json={}
    )
    assert response.status_code == 422
    assert token not in response.text


def test_versioned_draft_publish_replay_and_idempotency(client_db):
    client, engine = client_db
    initial = client.post("/api/v1/workflows", json=workflow()).json()
    path = f"/api/v1/workflows/{initial['id']}"
    assert initial["draft_version"] == initial["published_version"] == 1
    data = workflow()
    data["definition"]["nodes"][2]["config"] = {"value": "revision two"}
    saved = client.put(f"{path}/draft", json=data)
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft_version"] == 2
    assert saved.json()["published_version"] == 1
    token = client.post(f"{path}/webhook").json()["token"]
    hooked = client.post(
        f"/api/v1/webhooks/{initial['id']}",
        headers={"X-Webhook-Token": token},
        json={"ready": True, "id": 17},
    )
    assert hooked.status_code == 202, hooked.text
    assert hooked.json()["workflow_version"] == 1

    payload = {"input": {"ready": True, "id": 17}}
    headers = {"Idempotency-Key": "same-order"}
    manual = client.post(f"{path}/run", json=payload, headers=headers).json()
    assert manual["workflow_version"] == 2
    assert (
        client.post(f"{path}/run", json=payload, headers=headers).json()["id"]
        == manual["id"]
    )
    assert client.post(f"{path}/run", json={}, headers=headers).status_code == 409
    published = client.post(f"{path}/publish")
    assert published.status_code == 200 and published.json()["published_version"] == 2
    assert [version["number"] for version in client.get(f"{path}/versions").json()] == [
        2,
        1,
    ]
    execution = f"/api/v1/executions/{hooked.json()['id']}"
    assert client.post(f"{execution}/replay").status_code == 409
    with Session(engine) as db:
        run_execution(db, UUID(hooked.json()["id"]), [])
    replay = client.post(f"{execution}/replay", headers=headers).json()
    assert replay["trigger"] == "replay"
    assert replay["replay_of"] == hooked.json()["id"]
    assert replay["workflow_version"] == 1
    replay_path = f"/api/v1/executions/{replay['id']}"
    assert client.post(f"{replay_path}/cancel").json()["status"] == "cancelled"
    with Session(engine) as db:
        run_execution(db, UUID(replay["id"]), [])
    assert client.get(replay_path).json()["status"] == "cancelled"


@pytest.mark.parametrize("capture", [True, False])
def test_http_failure_routes_only_when_explicitly_captured(capture):
    from time import monotonic

    from backend.engine.executor import NodeError, execute
    from backend.schemas.workflows import Definition

    definition = Definition.model_validate(
        {
            "nodes": [
                node("start", "trigger", {}),
                node(
                    "request",
                    "http",
                    {
                        "method": "GET",
                        "url": "https://example.test",
                        "on_error": "output" if capture else "stop",
                    },
                ),
                node(
                    "choose",
                    "condition",
                    {"left": "{{request.ok}}", "operator": "eq", "right": True},
                ),
                node("recover", "transform", {"value": "{{request.error}}"}),
            ],
            "edges": [
                edge("start", "request"),
                edge("request", "choose"),
                edge("choose", "recover", "false"),
            ],
        }
    )

    def failed_request(*_):
        raise NodeError("Upstream unavailable")

    steps = []
    failure = execute(definition, {}, failed_request, steps.append, monotonic() + 5)
    if capture:
        assert failure is None
        assert steps[1].status == "handled"
        assert steps[1].output == {
            "ok": False,
            "value": None,
            "error": "Upstream unavailable",
        }
        assert steps[-1].output == "Upstream unavailable"
    else:
        assert failure and "Upstream unavailable" in failure
        assert steps[1].status == "failed"
        assert len(steps) == 2
