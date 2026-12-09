from typing import Annotated
from unittest.mock import MagicMock

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.db.session import get_session
from backend.main import create_app


@pytest.fixture
def app_resources(monkeypatch):
    engine = MagicMock()
    redis = MagicMock()
    monkeypatch.setattr("backend.main.create_database_engine", lambda _: engine)
    monkeypatch.setattr("backend.main.create_redis_client", lambda _: redis)
    settings = Settings(
        _env_file=None,
        postgres_password="test",
        cors_origins=["https://flowpilot.example"],
    )
    return create_app(settings), engine, redis


def test_root_and_liveness_do_not_probe_dependencies(app_resources):
    app, engine, redis = app_resources
    with TestClient(app) as client:
        assert client.get("/").json() == {"name": "FlowPilot"}
        response = client.get("/api/v1/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        engine.connect.assert_not_called()
        redis.ping.assert_not_called()
    engine.dispose.assert_called_once()
    redis.close.assert_called_once()


@pytest.mark.parametrize(
    "postgres_up,redis_up", [(True, True), (True, False), (False, True), (False, False)]
)
def test_readiness(app_resources, postgres_up, redis_up):
    app, engine, redis = app_resources
    if not postgres_up:
        engine.connect.side_effect = OperationalError(
            None, None, RuntimeError("private-pg-error")
        )
    if not redis_up:
        redis.ping.side_effect = RedisConnectionError("private-redis-error")

    with TestClient(app) as client:
        response = client.get("/api/v1/health/ready")

    ready = postgres_up and redis_up
    assert response.status_code == (200 if ready else 503)
    assert response.json() == {
        "status": "ready" if ready else "unavailable",
        "checks": {
            "postgres": "ok" if postgres_up else "unavailable",
            "redis": "ok" if redis_up else "unavailable",
        },
    }
    assert "private-" not in response.text
    engine.connect.assert_called_once()
    redis.ping.assert_called_once()
    if postgres_up:
        execute = engine.connect.return_value.__enter__.return_value.execute
        assert str(execute.call_args.args[0]) == "SELECT 1"


def test_cors_only_allows_configured_origin(app_resources):
    app, _, _ = app_resources
    with TestClient(app) as client:
        allowed = client.get("/", headers={"Origin": "https://flowpilot.example"})
        denied = client.get("/", headers={"Origin": "https://other.example"})
    assert allowed.headers["access-control-allow-origin"] == "https://flowpilot.example"
    assert "access-control-allow-origin" not in denied.headers


def test_request_sessions_are_distinct_and_close(app_resources):
    app, _, _ = app_resources

    @app.get("/test/session")
    def session_scope(session: Annotated[Session, Depends(get_session)]):
        return {"session_id": id(session)}

    with TestClient(app) as client:
        first, second = MagicMock(), MagicMock()
        app.state.session_factory = MagicMock(side_effect=[first, second])
        assert client.get("/test/session").json() == {
            "session_id": id(first.__enter__.return_value)
        }
        assert client.get("/test/session").json() == {
            "session_id": id(second.__enter__.return_value)
        }
    first.__exit__.assert_called_once()
    second.__exit__.assert_called_once()
