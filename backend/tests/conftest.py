import base64
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.core.config import Settings
from backend.main import create_app
from backend.models.security import INITIAL_WORKSPACE_ID, Base, Workspace

TEST_PASSWORD = "test-only password valid length"
BOOTSTRAP = "test-only-installation-token-long-enough"
CSRF = {"X-FlowPilot-CSRF": "1"}
WORKSPACE_HEADER = {"X-Workspace-Id": str(INITIAL_WORKSPACE_ID)}


def bootstrap(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/bootstrap",
        headers={**CSRF, "X-Bootstrap-Token": BOOTSTRAP},
        json={"email": "owner@example.test", "password": TEST_PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    return response.json()


class LocalCounters:
    def __init__(self):
        self.count = Counter()

    def close(self) -> None:
        pass

    def eval(self, _script, _keys, key, _expiry):
        self.count[key] += 1
        return self.count[key]


@pytest.fixture
def security_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Workspace(id=INITIAL_WORKSPACE_ID, name="Default workspace"))
        db.commit()
    redis = LocalCounters()
    monkeypatch.setattr("backend.main.create_database_engine", lambda _: engine)
    monkeypatch.setattr("backend.main.create_redis_client", lambda _: redis)
    app = create_app(
        Settings(
            _env_file=None,
            postgres_password="test",
            bootstrap_token=BOOTSTRAP,
            credential_key=base64.urlsafe_b64encode(bytes(range(32))).decode(),
            smtp_host="smtp.example.test",
            smtp_sender="reset@example.test",
            reset_frontend_origin="https://flowpilot.example.test",
        )
    )
    with TestClient(app, base_url="https://testserver") as client:
        client.headers.update(CSRF)
        yield client, engine
