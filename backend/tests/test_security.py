from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import BOOTSTRAP, TEST_PASSWORD, WORKSPACE_HEADER, bootstrap
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_workflows import workflow

from backend.api.access import COOKIE
from backend.models.security import ApiKey, Credential, LoginSession, User

BASE = "/api/v1"


def new_workspace(client, name="Secondary"):
    response = client.post(f"{BASE}/workspaces", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_member(client, workspace, role, email="member@example.test"):
    response = client.post(
        f"{BASE}/workspaces/{workspace}/invitations",
        json={"email": email, "role": role},
    )
    assert response.status_code == 201, response.text
    token = response.json()["token"]
    client.cookies.clear()
    accepted = client.post(
        f"{BASE}/auth/invitations/accept",
        json={"token": token, "password": TEST_PASSWORD},
    )
    assert accepted.status_code == 200, accepted.text
    assert (
        client.post(
            f"{BASE}/auth/invitations/accept", json={"token": token}
        ).status_code
        == 400
    )
    return accepted.json()["id"]


def test_session_and_bootstrap_are_secure(security_client):
    client, db_engine = security_client
    assert client.get(f"{BASE}/workflows", headers=WORKSPACE_HEADER).status_code == 401
    owner = bootstrap(client)
    assert client.get(f"{BASE}/auth/me").json() == owner
    again = client.post(
        f"{BASE}/auth/bootstrap",
        headers={"X-Bootstrap-Token": BOOTSTRAP},
        json={"email": "other@example.test", "password": TEST_PASSWORD},
    )
    assert again.status_code == 409
    assert (
        client.post(
            f"{BASE}/workflows",
            json=workflow(),
            headers={**WORKSPACE_HEADER, "X-FlowPilot-CSRF": "0"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/workflows",
            json=workflow(),
            headers={**WORKSPACE_HEADER, "Origin": "https://foreign.test"},
        ).status_code
        == 403
    )

    raw_cookie = client.cookies.get(COOKIE)
    with Session(db_engine) as db:
        user = db.get(User, UUID(owner["id"]))
        session = db.scalar(select(LoginSession))
        assert user.password_hash.startswith("scrypt-v1$")
        assert TEST_PASSWORD not in user.password_hash
        assert session.token_hash != raw_cookie
        session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert client.get(f"{BASE}/auth/me").status_code == 401
    wrong = client.post(
        f"{BASE}/auth/login", json={"email": owner["email"], "password": "wrong"}
    )
    assert wrong.status_code == 401
    correct = client.post(
        f"{BASE}/auth/login", json={"email": owner["email"], "password": TEST_PASSWORD}
    )
    assert correct.status_code == 200
    current_cookie = client.cookies.get(COOKIE)
    assert current_cookie != raw_cookie
    assert client.post(f"{BASE}/auth/logout").status_code == 204
    client.cookies.set(COOKIE, current_cookie)
    assert client.get(f"{BASE}/auth/me").status_code == 401


@pytest.mark.parametrize("role", ["viewer", "editor"])
def test_members_cannot_read_or_mutate_foreign_workflows_or_executions(
    security_client, role
):
    client, _ = security_client
    bootstrap(client)
    created = client.post(
        f"{BASE}/workflows", headers=WORKSPACE_HEADER, json=workflow()
    )
    assert created.status_code == 201
    foreign = f"{BASE}/workflows/{created.json()['id']}"
    execution = client.post(f"{foreign}/run", headers=WORKSPACE_HEADER, json={})
    assert execution.status_code == 202
    workspace = new_workspace(client)
    user_id = add_member(client, workspace, role)
    own = {"X-Workspace-Id": workspace}

    for method, endpoint, kwargs in (
        ("get", foreign, {}),
        ("put", foreign, {"json": workflow()}),
        ("delete", foreign, {}),
        ("get", f"{foreign}/executions", {}),
        ("post", f"{foreign}/run", {"json": {}}),
        ("post", f"{foreign}/webhook", {}),
        ("delete", f"{foreign}/webhook", {}),
        ("get", f"{BASE}/executions/{execution.json()['id']}", {}),
    ):
        result = getattr(client, method)(endpoint, headers=own, **kwargs)
        assert result.status_code == (
            403 if role == "viewer" and method != "get" else 404
        )
    assert client.get(f"{BASE}/workflows", headers=WORKSPACE_HEADER).status_code == 404
    assert client.get(f"{BASE}/workflows", headers=own).json() == []
    assert client.get(f"{BASE}/workspaces/{workspace}/members").status_code == 200
    assert client.get(f"{BASE}/workspaces/{workspace}/audit").status_code == 403
    assert (
        client.patch(
            f"{BASE}/workspaces/{workspace}/members/{user_id}", json={"role": "admin"}
        ).status_code
        == 403
    )
    assert client.post(
        f"{BASE}/workflows", headers=own, json=workflow()
    ).status_code == (403 if role == "viewer" else 201)


def test_reset_delivery_revokes_sessions_and_cannot_be_replayed(
    security_client, monkeypatch
):
    client, _ = security_client
    account = bootstrap(client)
    deliveries = []
    monkeypatch.setattr(
        "backend.api.auth.send_reset",
        lambda _, email, token: deliveries.append((email, token)),
    )
    known = client.post(
        f"{BASE}/auth/password-reset/request", json={"email": account["email"]}
    )
    unknown = client.post(
        f"{BASE}/auth/password-reset/request", json={"email": "unknown@example.test"}
    )
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert len(deliveries) == 1 and deliveries[0][0] == account["email"]
    password = "new test password"
    submission = {"token": deliveries[0][1], "password": password}
    assert (
        client.post(f"{BASE}/auth/password-reset/confirm", json=submission).status_code
        == 204
    )
    assert client.get(f"{BASE}/auth/me").status_code == 401
    assert (
        client.post(f"{BASE}/auth/password-reset/confirm", json=submission).status_code
        == 400
    )
    assert (
        client.post(
            f"{BASE}/auth/login", json={"email": account["email"], "password": password}
        ).status_code
        == 200
    )


def test_api_keys_and_credentials_are_scoped(security_client):
    client, engine = security_client
    bootstrap(client)
    first = new_workspace(client)
    second = new_workspace(client)
    first_path = f"{BASE}/workspaces/{first}"
    second_path = f"{BASE}/workspaces/{second}"
    keys = f"{first_path}/api-keys"
    issued = client.post(keys, json={"name": "reader", "scopes": ["workflows:read"]})
    assert issued.status_code == 201, issued.text
    assert issued.headers["cache-control"] == "no-store"
    raw = issued.json()["token"]
    key_headers = {"Authorization": f"Bearer {raw}", "X-Workspace-Id": first}
    assert client.get(f"{BASE}/workflows", headers=key_headers).status_code == 200
    assert (
        client.post(
            f"{BASE}/workflows", headers=key_headers, json=workflow()
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"{BASE}/workflows", headers={**key_headers, "X-Workspace-Id": second}
        ).status_code
        == 404
    )
    assert raw not in client.get(keys).text

    secret = "opaque test credential from a provider"
    created = client.post(
        f"{first_path}/credentials",
        json={"name": "CRM", "kind": "http", "secret": secret},
    )
    assert created.status_code == 201, created.text
    credential_id = created.json()["id"]
    assert secret not in created.text
    assert client.get(f"{second_path}/credentials").json() == []
    assert (
        client.delete(f"{second_path}/credentials/{credential_id}").status_code == 404
    )
    assert client.get(f"{first_path}/credentials").json()[0]["id"] == credential_id
    with Session(engine) as db:
        key = db.scalar(select(ApiKey))
        credential = db.get(Credential, UUID(credential_id))
        assert raw != key.token_hash
        assert secret.encode() not in credential.ciphertext
    assert client.delete(f"{keys}/{issued.json()['id']}").status_code == 204
    assert client.get(f"{BASE}/workflows", headers=key_headers).status_code == 401
    audit = client.get(f"{first_path}/audit").json()
    assert {item["action"] for item in audit} >= {
        "api_key.created",
        "api_key.revoked",
        "credential.created",
    }
    assert all(item["user_id"] for item in audit)


def test_throttle_and_foreign_workspace_id(security_client):
    client, _ = security_client
    email = "unknown@example.test"
    for _ in range(5):
        assert (
            client.post(
                f"{BASE}/auth/password-reset/request", json={"email": email}
            ).status_code
            == 202
        )
    limited = client.post(f"{BASE}/auth/password-reset/request", json={"email": email})
    assert limited.status_code == 429 and limited.headers["retry-after"]
    bootstrap(client)
    assert client.get(f"{BASE}/workspaces/{uuid4()}/members").status_code == 404


def test_signed_webhook_checks_body_timestamp_and_delivery_replay(security_client):
    from hmac import digest

    client, _ = security_client
    bootstrap(client)
    created = client.post(
        f"{BASE}/workflows", headers=WORKSPACE_HEADER, json=workflow()
    )
    workflow_id = created.json()["id"]
    issued = client.post(
        f"{BASE}/workflows/{workflow_id}/webhook?mode=signed", headers=WORKSPACE_HEADER
    )
    assert issued.status_code == 200, issued.text
    token = issued.json()["token"]
    client.cookies.clear()
    path = f"{BASE}/webhooks/{workflow_id}"
    body = b'{"ready":true}'
    timestamp = str(int(datetime.now(UTC).timestamp()))
    delivery = "supplier-42"
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Delivery": delivery,
        "X-Webhook-Signature": digest(
            token.encode(), f"{timestamp}.{delivery}.".encode() + body, "sha256"
        ).hex(),
    }
    assert (
        client.post(
            path,
            content=body,
            headers={"Content-Type": "application/json", "X-Webhook-Token": token},
        ).status_code
        == 401
    )
    result = client.post(path, content=body, headers=headers)
    assert result.status_code == 202, result.text
    assert (
        client.post(path, content=body, headers=headers).json()["id"]
        == result.json()["id"]
    )
    assert (
        client.post(path, content=b'{"ready":false}', headers=headers).status_code
        == 401
    )
    old = str(int(datetime.now(UTC).timestamp()) - 600)
    stale = {
        **headers,
        "X-Webhook-Timestamp": old,
        "X-Webhook-Signature": digest(
            token.encode(), f"{old}.{delivery}.".encode() + body, "sha256"
        ).hex(),
    }
    assert client.post(path, content=body, headers=stale).status_code == 401
    assert (
        client.post(
            path, content=b'"' + b"x" * (400 * 1024) + b'"', headers=headers
        ).status_code
        == 413
    )
