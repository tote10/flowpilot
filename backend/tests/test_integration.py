from uuid import uuid4

import pytest
from celery.contrib.testing.worker import start_worker
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.workers.celery_app import create_celery_app


@pytest.mark.integration
def test_readiness_with_local_postgres_and_redis():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgres": "ok", "redis": "ok"},
    }


@pytest.mark.integration
def test_celery_diagnostic_through_redis():
    queue = f"flowpilot-diagnostic-{uuid4().hex}"
    with (
        create_celery_app() as app,
        start_worker(
            app, queues=[queue], perform_ping_check=False, shutdown_timeout=10
        ),
    ):
        result = app.send_task("flowpilot.diagnostic", queue=queue)
        try:
            assert result.get(timeout=10) == "ok"
        finally:
            result.forget()
