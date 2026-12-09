from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from conftest import WORKSPACE_HEADER, bootstrap
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_workflows import workflow

from backend.engine.cron import next_occurrence, parse_cron
from backend.models.workflows import Execution, Workflow
from backend.services.executions import collect_pending, run_execution


def test_cron_handles_dst_gap_and_fold():
    zone = ZoneInfo("America/New_York")
    twice = parse_cron("30 1 * * *")
    assert next_occurrence(
        twice, zone, datetime(2026, 11, 1, 5, 29, tzinfo=UTC)
    ) == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert next_occurrence(
        twice, zone, datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    ) == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    assert next_occurrence(
        parse_cron("30 2 * * *"), zone, datetime(2026, 3, 8, 0, tzinfo=UTC)
    ) == datetime(2026, 3, 9, 6, 30, tzinfo=UTC)


def test_cron_executes_published_version_and_keeps_time_budget(security_client):
    client, engine = security_client
    bootstrap(client)
    data = {
        **workflow(),
        "cron": "*/5 * * * *",
        "timezone": "UTC",
        "timeout_seconds": 8,
    }
    response = client.post("/api/v1/workflows", json=data, headers=WORKSPACE_HEADER)
    assert response.status_code == 201, response.text
    workflow_id = UUID(response.json()["id"])
    assert (
        client.post(
            "/api/v1/workflows",
            json={**data, "cron": "0 0 31 2 *"},
            headers=WORKSPACE_HEADER,
        ).status_code
        == 422
    )
    now = datetime(2026, 12, 9, 19, 0, 2, tzinfo=UTC)
    with Session(engine) as db:
        db.execute(
            update(Workflow)
            .where(Workflow.id == workflow_id)
            .values(next_run_at=now - timedelta(seconds=2))
        )
        db.commit()
        dispatched = collect_pending(db, now)
        assert len(dispatched) == 1
        queued = db.get(Execution, dispatched[0])
        assert queued.workflow_version == 1
        assert queued.timeout_seconds == 8
        assert queued.trigger == "schedule"
        assert db.get(Workflow, workflow_id).next_run_at.replace(
            tzinfo=UTC
        ) == now.replace(minute=5, second=0)


def test_runtime_reclaims_only_stale_jobs_and_bounds_retention(security_client):
    client, engine = security_client
    bootstrap(client)
    created = client.post(
        "/api/v1/workflows", json=workflow(), headers=WORKSPACE_HEADER
    ).json()
    endpoint = f"/api/v1/workflows/{created['id']}/run"
    ids = [
        UUID(client.post(endpoint, json={}, headers=WORKSPACE_HEADER).json()["id"])
        for _ in range(3)
    ]
    now = datetime.now(UTC)
    with Session(engine) as db:
        run_execution(db, ids[0], [])
        run_execution(db, ids[1], [])
        db.execute(
            update(Execution)
            .where(Execution.id == ids[0])
            .values(finished_at=now - timedelta(days=4))
        )
        db.execute(
            update(Execution)
            .where(Execution.id == ids[2])
            .values(
                status="running",
                started_at=now - timedelta(minutes=2),
                deadline_at=now - timedelta(seconds=40),
            )
        )
        db.commit()
        collect_pending(db, now, 2)
        remaining = {row.id: row for row in db.scalars(select(Execution))}
        assert ids[0] not in remaining
        assert remaining[ids[1]].finished_at is not None
        assert remaining[ids[2]].status == "failed"
        assert "Worker stopped" in remaining[ids[2]].error


def test_invoice_template_runs_bounded_loop_and_exports_excel(security_client):
    import json
    from pathlib import Path

    client, engine = security_client
    bootstrap(client)
    template = (
        Path(__file__).resolve().parents[2] / "examples/templates/invoice-register.json"
    )
    response = client.post(
        "/api/v1/workflows",
        json=json.loads(template.read_text()),
        headers=WORKSPACE_HEADER,
    )
    assert response.status_code == 201, response.text
    endpoint = f"/api/v1/workflows/{response.json()['id']}/run"
    invoice = {"reference": "INV-4", "customer": "Acme", "total": 125.1}
    for count, expected in [(1, "succeeded"), (101, "failed")]:
        started = client.post(
            endpoint,
            json={"input": {"invoices": [invoice] * count}},
            headers=WORKSPACE_HEADER,
        )
        execution_id = UUID(started.json()["id"])
        with Session(engine) as db:
            run_execution(db, execution_id, [])
        result = client.get(
            f"/api/v1/executions/{execution_id}", headers=WORKSPACE_HEADER
        ).json()
        assert result["status"] == expected, result
        if expected == "succeeded":
            assert result["steps"][1]["output"] == [["INV-4", "Acme", 125.1]]
            assert result["steps"][2]["output"]["content"].startswith("UEs")
        else:
            assert "item limit" in result["error"]


def test_execution_event_stream_scopes_the_final_snapshot(security_client):
    client, engine = security_client
    bootstrap(client)
    created = client.post(
        "/api/v1/workflows", json=workflow(), headers=WORKSPACE_HEADER
    ).json()
    started = client.post(
        f"/api/v1/workflows/{created['id']}/run", json={}, headers=WORKSPACE_HEADER
    )
    execution_id = UUID(started.json()["id"])
    with Session(engine) as db:
        run_execution(db, execution_id, [])
    stream = f"/api/v1/executions/{execution_id}/events"
    other = client.post("/api/v1/workspaces", json={"name": "Other"}).json()["id"]
    assert client.get(stream, headers={"X-Workspace-Id": other}).status_code == 404
    events = client.get(stream, headers=WORKSPACE_HEADER)
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert "event: execution" in events.text and '"status":"failed"' in events.text


def test_pinned_subworkflow_keeps_its_output_after_child_is_updated(security_client):
    from test_workflows import edge, node

    client, engine = security_client
    bootstrap(client)
    child_data = {
        "name": "Child",
        "definition": {
            "nodes": [
                node("start", "trigger"),
                node("return", "transform", {"value": "{{input.id}}"}),
            ],
            "edges": [edge("start", "return")],
        },
    }
    child = client.post(
        "/api/v1/workflows", json=child_data, headers=WORKSPACE_HEADER
    ).json()
    config = {
        "workflow_id": child["id"],
        "version": 1,
        "input": "{{input}}",
        "output_node": "return",
    }
    parent_data = {
        "name": "Parent",
        "definition": {
            "nodes": [node("start", "trigger"), node("call", "subworkflow", config)],
            "edges": [edge("start", "call")],
        },
    }
    foreign_workspace = client.post(
        "/api/v1/workspaces", json={"name": "Other"}
    ).json()["id"]
    assert (
        client.post(
            "/api/v1/workflows",
            json=parent_data,
            headers={"X-Workspace-Id": foreign_workspace},
        ).status_code
        == 422
    )
    parent = client.post(
        "/api/v1/workflows", json=parent_data, headers=WORKSPACE_HEADER
    )
    assert parent.status_code == 201, parent.text
    child_data["definition"]["nodes"][1]["config"] = {"value": "updated"}
    assert (
        client.put(
            f"/api/v1/workflows/{child['id']}",
            json=child_data,
            headers=WORKSPACE_HEADER,
        ).status_code
        == 200
    )
    response = client.post(
        f"/api/v1/workflows/{parent.json()['id']}/run",
        json={"input": {"id": 17}},
        headers=WORKSPACE_HEADER,
    )
    execution_id = UUID(response.json()["id"])
    with Session(engine) as db:
        run_execution(db, execution_id, [])
    result = client.get(
        f"/api/v1/executions/{execution_id}", headers=WORKSPACE_HEADER
    ).json()
    assert result["status"] == "succeeded", result
    assert result["steps"][1]["output"] == 17


def test_parallel_independent_nodes_run_together_before_join():
    from threading import Barrier
    from time import monotonic

    from test_workflows import edge, node

    from backend.engine.executor import execute
    from backend.schemas.workflows import Definition

    setup = Definition.model_validate(
        {
            "parallelism": 2,
            "nodes": [
                node("start", "trigger"),
                node(
                    "first",
                    "http",
                    {"method": "GET", "url": "https://first.example.test"},
                ),
                node(
                    "second",
                    "http",
                    {"method": "GET", "url": "https://second.example.test"},
                ),
                node("join", "transform", {"value": ["{{first}}", "{{second}}"]}),
            ],
            "edges": [
                edge("start", "first"),
                edge("start", "second"),
                edge("first", "join"),
                edge("second", "join"),
            ],
        }
    )
    together = Barrier(2)

    def request(_config, _data, url):
        together.wait(timeout=3)
        return url

    steps = []
    assert execute(setup, None, request, steps.append, monotonic() + 6) is None
    assert steps[-1].output == [
        "https://first.example.test",
        "https://second.example.test",
    ]


def test_parallel_validation_rejects_an_implicit_sibling_dependency(security_client):
    from test_workflows import edge, node

    client, _ = security_client
    bootstrap(client)
    response = client.post(
        "/api/v1/workflows",
        headers=WORKSPACE_HEADER,
        json={
            "name": "Invalid sibling reference",
            "definition": {
                "parallelism": 2,
                "nodes": [
                    node("start", "trigger"),
                    node("a", "transform", {"value": "value"}),
                    node("b", "transform", {"value": "{{a}}"}),
                ],
                "edges": [edge("start", "a"), edge("start", "b")],
            },
        },
    )
    assert response.status_code == 422
    assert "upstream" in response.json()["detail"]
