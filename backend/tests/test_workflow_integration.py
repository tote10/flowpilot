import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from celery.contrib.testing.worker import start_worker
from conftest import BOOTSTRAP, CSRF, WORKSPACE_HEADER, bootstrap
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from backend.core.config import Settings
from backend.db.session import create_database_engine
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext
from backend.main import create_app
from backend.models.workflows import Execution, Workflow
from backend.services.executions import run_execution
from backend.workers.celery_app import create_celery_app

pytestmark = pytest.mark.integration


@pytest.fixture
def http_server() -> Iterator[tuple[str, list]]:
    received: list = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            received.append(json.loads(data))
            if len(received) == 1:
                self.send_error(503)
                return
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"accepted":true}')

        def log_message(self, *_args) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            worker.join()


def test_migrated_postgres_and_redis_workers(monkeypatch, http_server):
    origin, received = http_server
    settings = Settings(
        http_allowed_origins=[origin],
        http_private_origins=[origin],
        bootstrap_token=BOOTSTRAP,
        session_cookie_secure=True,
        rate_limit_namespace=f"test_{uuid4().hex}",
    )
    root_engine = create_database_engine(settings)
    schema = f"flowpilot_test_{uuid4().hex}"
    with root_engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(
        settings.database_url, connect_args={"options": f"-c search_path={schema}"}
    )
    monkeypatch.setattr("backend.main.create_database_engine", lambda _: engine)
    monkeypatch.setattr(
        "backend.workers.celery_app.create_database_engine", lambda _: engine
    )
    try:
        migration = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with engine.begin() as connection:
            migration.attributes["connection"] = connection
            command.upgrade(migration, "20261209_workflows")
            connection.execute(
                text("""
                INSERT INTO workflows (id, name, definition, created_at, updated_at)
                VALUES (:id, 'Existing workflow', :definition, now(), now())
            """),
                {
                    "id": uuid4(),
                    "definition": json.dumps(
                        {
                            "nodes": [
                                {
                                    "id": "old",
                                    "type": "trigger",
                                    "label": "Old workflow",
                                    "position": {"x": 0, "y": 0},
                                    "config": {},
                                }
                            ],
                            "edges": [],
                        }
                    ),
                },
            )
            command.upgrade(migration, "head")
        with engine.connect() as connection:
            migration.attributes["connection"] = connection
            command.check(migration)
        rows = CONNECTORS["postgres.read_rows"].invoke(
            {"schema_name": schema, "table": "workflows", "columns": ["name"]},
            ConnectorContext(
                monotonic() + 5,
                json.dumps(
                    {
                        "username": settings.postgres_user,
                        "password": settings.postgres_password.get_secret_value(),
                        "database": settings.postgres_db,
                    }
                ),
                postgres=(settings.postgres_host, settings.postgres_port, False),
            ),
        )
        assert rows == {"columns": ["name"], "rows": [["Existing workflow"]]}

        with (
            create_celery_app(settings) as celery,
            TestClient(create_app(settings), base_url="https://testserver") as client,
        ):
            assert (
                client.get("/api/v1/workflows", headers=WORKSPACE_HEADER).status_code
                == 401
            )
            bootstrap(client)
            client.headers.update({**CSRF, **WORKSPACE_HEADER})
            assert (
                client.get("/api/v1/workflows").json()[0]["name"] == "Existing workflow"
            )
            celery.conf.task_default_queue = schema
            with start_worker(
                celery, queues=[schema], perform_ping_check=False, shutdown_timeout=15
            ):
                run_end_to_end(client, celery, engine, origin, received)
            verify_workspace_concurrency(client, engine, settings, monkeypatch)
        with (
            pytest.raises(DBAPIError, match="Restore a pre-upgrade backup"),
            engine.begin() as connection,
        ):
            migration.attributes["connection"] = connection
            command.downgrade(migration, "base")
    finally:
        engine.dispose()
        with root_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        root_engine.dispose()


def run_end_to_end(client, celery, engine, origin, received) -> None:
    response = client.post(
        "/api/v1/workflows",
        json={
            "name": "Send a message",
            "schedule_seconds": 60,
            "definition": {
                "nodes": [
                    {
                        "id": "start",
                        "label": "Start",
                        "type": "trigger",
                        "position": {"x": 0, "y": 0},
                        "config": {},
                    },
                    {
                        "id": "post",
                        "label": "Send",
                        "type": "http",
                        "position": {"x": 200, "y": 0},
                        "config": {
                            "method": "POST",
                            "url": f"{origin}/messages",
                            "body": "{{input}}",
                            "retries": 1,
                        },
                    },
                ],
                "edges": [{"source": "start", "target": "post"}],
            },
        },
    )
    assert response.status_code == 201, response.text
    workflow_id = response.json()["id"]
    path = f"/api/v1/workflows/{workflow_id}"
    started = client.post(f"{path}/run", json={"input": {"message": "hello"}})
    assert started.status_code == 202, started.text
    celery.send_task("flowpilot.dispatch")
    manual = wait_for_execution(client, started.json()["id"])
    assert manual["status"] == "succeeded", manual
    assert manual["steps"][1]["attempts"] == 2
    assert manual["steps"][1]["output"] == {"status": 201, "body": {"accepted": True}}
    assert received == [{"message": "hello"}, {"message": "hello"}]

    token = client.post(f"{path}/webhook").json()["token"]
    hooked = client.post(
        f"/api/v1/webhooks/{workflow_id}",
        headers={"X-Webhook-Token": token},
        json=[1, 2],
    )
    assert hooked.status_code == 202, hooked.text
    with engine.begin() as connection:
        connection.execute(
            update(Workflow)
            .where(Workflow.id == UUID(workflow_id))
            .values(next_run_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    celery.send_task("flowpilot.dispatch")
    result = wait_for_execution(client, hooked.json()["id"])
    assert result["status"] == "succeeded", result
    assert [1, 2] in received
    history = client.get(f"{path}/executions").json()
    scheduled = next(item for item in history if item["trigger"] == "schedule")
    schedule_result = wait_for_execution(client, scheduled["id"])
    assert schedule_result["status"] == "succeeded", schedule_result
    assert "scheduled_for" in schedule_result["input"]


def wait_for_execution(client: TestClient, execution_id: str) -> dict:
    deadline = monotonic() + 12
    while monotonic() < deadline:
        data = client.get(f"/api/v1/executions/{execution_id}").json()
        if data["status"] in {"succeeded", "failed"}:
            return data
        sleep(0.1)
    pytest.fail(f"Execution {execution_id} did not finish")


def verify_workspace_concurrency(client, engine, settings, monkeypatch) -> None:
    settings = settings.model_copy(update={"workspace_concurrency": 1})
    workflow_id = client.get("/api/v1/workflows").json()[0]["id"]
    path = f"/api/v1/workflows/{workflow_id}/run"
    first_id = UUID(client.post(path, json={}).json()["id"])
    second_id = UUID(client.post(path, json={}).json()["id"])
    active = Event()
    release = Event()

    def controlled_execution(*_args, **_kwargs):
        active.set()
        assert release.wait(8)

    monkeypatch.setattr("backend.services.executions.execute", controlled_execution)

    def run(execution_id):
        with Session(engine) as session:
            run_execution(session, execution_id, [], settings=settings)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(run, first_id)
        try:
            assert active.wait(5)
            workers.submit(run, second_id).result(timeout=5)
            with Session(engine) as session:
                assert session.get(Execution, first_id).status == "running"
                assert session.get(Execution, second_id).status == "queued"
        finally:
            release.set()
        first.result(timeout=5)
        workers.submit(run, second_id).result(timeout=5)
    with Session(engine) as session:
        assert session.get(Execution, second_id).status == "succeeded"
