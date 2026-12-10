import json
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from time import monotonic
from uuid import UUID

import pytest
from conftest import WORKSPACE_HEADER, bootstrap
from sqlalchemy.orm import Session

from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext
from backend.models.files import WorkspaceFile
from backend.services.executions import collect_pending, run_execution


def upload(client, filename, content, headers=WORKSPACE_HEADER):
    return client.post(
        "/api/v1/files",
        headers=headers,
        json={"filename": filename, "content": b64encode(content).decode()},
    )


def test_file_storage_is_scoped_and_expired_files_are_removed(
    security_client, monkeypatch
):
    client, engine = security_client
    assert client.get("/api/v1/files", headers=WORKSPACE_HEADER).status_code == 401
    bootstrap(client)
    other = client.post("/api/v1/workspaces", json={"name": "Other"}).json()["id"]
    other_headers = {"X-Workspace-Id": other}
    assert upload(client, "../secret.csv", b"a,b").status_code == 422
    assert upload(client, "empty.csv", b"").status_code == 422
    assert upload(client, "oversized.csv", b"x" * (128 * 1024 + 1)).status_code == 422
    assert (
        client.post(
            "/api/v1/files",
            headers={**WORKSPACE_HEADER, "Origin": "https://foreign.test"},
            json={"filename": "orders.csv", "content": "QQ=="},
        ).status_code
        == 403
    )
    monkeypatch.setattr("backend.services.files.FILE_LIMIT", 1)
    response = upload(client, "orders.csv", b"a,b\n1,2\n")
    assert response.status_code == 201, response.text
    item = response.json()
    assert "content" not in item
    path = f"/api/v1/files/{item['id']}"
    assert client.get("/api/v1/files", headers=other_headers).json() == []
    assert client.get(path, headers=other_headers).status_code == 404
    assert client.delete(path, headers=other_headers).status_code == 404
    download = client.get(path, headers=WORKSPACE_HEADER)
    assert download.content == b"a,b\n1,2\n"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["cache-control"] == "private, no-store"
    assert upload(client, "next.csv", b"x").status_code == 422
    with Session(engine) as db:
        row = db.get(WorkspaceFile, UUID(item["id"]))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert client.get(path, headers=WORKSPACE_HEADER).status_code == 404
    with Session(engine) as db:
        collect_pending(db, datetime.now(UTC))
        assert db.get(WorkspaceFile, UUID(item["id"])) is None
    second = upload(client, "next.csv", b"x").json()
    assert (
        client.delete(
            f"/api/v1/files/{second['id']}", headers=WORKSPACE_HEADER
        ).status_code
        == 204
    )


def test_csv_template_runs_with_stored_input_and_output(security_client):
    client, engine = security_client
    bootstrap(client)
    item = upload(
        client,
        "customers.csv",
        b"email,name,status\na@example.test, Alice ,active\na@example.test,Alice,active\nb@example.test,Bob,inactive\n",
    ).json()
    path = Path(__file__).resolve().parents[2] / "examples/templates/clean-csv.json"
    created = client.post(
        "/api/v1/workflows",
        headers=WORKSPACE_HEADER,
        json=json.loads(path.read_text()),
    )
    assert created.status_code == 201, created.text
    workflow = created.json()["id"]
    response = client.post(
        f"/api/v1/workflows/{workflow}/run",
        headers=WORKSPACE_HEADER,
        json={"input": {"file_id": item["id"]}},
    )
    assert response.status_code == 202, response.text
    execution_id = response.json()["id"]
    with Session(engine) as db:
        run_execution(db, UUID(execution_id), [])
    result = client.get(
        f"/api/v1/executions/{execution_id}", headers=WORKSPACE_HEADER
    ).json()
    assert result["status"] == "succeeded", result
    produced = result["steps"][-1]["output"]
    assert "content" not in produced
    download = client.get(
        f"/api/v1/files/{produced['file_id']}", headers=WORKSPACE_HEADER
    )
    assert download.content == b"email,name\r\na@example.test,Alice\r\n"

    foreign = client.post("/api/v1/workspaces", json={"name": "Other"}).json()["id"]
    foreign_file = upload(
        client, "foreign.csv", b"secret,row", {"X-Workspace-Id": foreign}
    ).json()
    denied = client.post(
        f"/api/v1/workflows/{workflow}/run",
        headers=WORKSPACE_HEADER,
        json={"input": {"file_id": foreign_file["id"]}},
    ).json()
    with Session(engine) as db:
        run_execution(db, UUID(denied["id"]), [])
    details = client.get(
        f"/api/v1/executions/{denied['id']}", headers=WORKSPACE_HEADER
    ).json()
    assert details["status"] == "failed"
    assert "missing or expired" in details["error"]
    assert "secret" not in str(details)


def test_table_merge_type_conversion_and_validation():
    connector = CONNECTORS["table.clean"]
    context = ConnectorContext(monotonic() + 5)
    params = {
        "rows": [["id", "amount"], [" A ", "12"]],
        "append": [[["id", "amount"], ["A", "2"], ["B", "3"]]],
        "deduplicate_by": ["id"],
        "convert": [{"column": "amount", "type": "integer"}],
        "required": ["id"],
        "columns": ["amount"],
    }
    assert connector.invoke(params, context) == {"rows": [["amount"], [12], [3]]}
    with pytest.raises(NodeError, match="same header"):
        connector.invoke({**params, "append": [[["amount", "id"]]]}, context)
    with pytest.raises(NodeError, match="converted"):
        connector.invoke({**params, "rows": [["id", "amount"], ["A", "2.5"]]}, context)
    with pytest.raises(NodeError, match="required"):
        connector.invoke({**params, "rows": [["id", "amount"], [" ", "2"]]}, context)


def test_pdf_page_selection_and_footer():
    context = ConnectorContext(monotonic() + 5)
    output = CONNECTORS["pdf.generate"].invoke(
        {"title": "Report", "text": "Line\n" * 80, "page_numbers": True}, context
    )
    result = CONNECTORS["pdf.extract"].invoke(
        {"content": output["content"], "pages": [2], "require_text": True}, context
    )
    assert len(result["pages"]) == 1
    assert "Page 2" in result["pages"][0]
    with pytest.raises(NodeError, match="unique and exist"):
        CONNECTORS["pdf.extract"].invoke(
            {"content": output["content"], "pages": [3]}, context
        )


def test_inbound_email_stores_only_supported_attachments(security_client):
    client, engine = security_client
    bootstrap(client)
    message = EmailMessage()
    message["From"] = "sender@example.test"
    message["Subject"] = "Statement"
    message.set_content("Attached")
    message.add_attachment(
        b"email,count\nfoo@example.test,2",
        maintype="text",
        subtype="csv",
        filename="report.csv",
    )
    message.add_attachment(
        b"ignore", maintype="text", subtype="html", filename="unsafe.html"
    )
    item = upload(client, "invoice.eml", message.as_bytes()).json()
    path = Path(__file__).resolve().parents[2] / "examples/templates/extract-email.json"
    response = client.post(
        "/api/v1/workflows", headers=WORKSPACE_HEADER, json=json.loads(path.read_text())
    )
    assert response.status_code == 201, response.text
    queued = client.post(
        f"/api/v1/workflows/{response.json()['id']}/run",
        headers=WORKSPACE_HEADER,
        json={"input": {"file_id": item["id"]}},
    ).json()
    with Session(engine) as db:
        run_execution(db, UUID(queued["id"]), [])
    result = client.get(
        f"/api/v1/executions/{queued['id']}", headers=WORKSPACE_HEADER
    ).json()
    assert result["status"] == "succeeded", result
    output = result["steps"][-1]["output"]
    assert "Attached" in output["text"]
    assert output["skipped_attachments"] == 1
    assert output["attachments"][0]["filename"] == "report.csv"


def test_ocr_adapter_accepts_only_configured_pdf_contract():
    calls = []

    def send(config, payload, url):
        calls.append((config.method, payload, url))
        return {"body": {"pages": ["Invoice Number: INV-5\nTotal: 42.50 USD"]}}

    params = {"content": b64encode(b"%PDF-fixture").decode(), "pages": [2]}
    context = ConnectorContext(
        monotonic() + 5, http=send, ocr_endpoint="http://ocr:8090/ocr"
    )
    result = CONNECTORS["pdf.ocr"].invoke(params, context)
    assert calls == [("POST", params, "http://ocr:8090/ocr")]
    assert CONNECTORS["invoice.read"].invoke(result, context) == {
        "reference": "INV-5",
        "amount": "42.50",
        "currency": "USD",
    }
    with pytest.raises(NodeError, match="OCR service is not configured"):
        CONNECTORS["pdf.ocr"].invoke(params, ConnectorContext(monotonic() + 5))
    with pytest.raises(NodeError, match="pages must be unique"):
        CONNECTORS["pdf.ocr"].invoke({**params, "pages": [2, 2]}, context)
    with pytest.raises(NodeError, match="explicit invoice number and total"):
        CONNECTORS["invoice.read"].invoke({"pages": ["Total: 42.50 USD"]}, context)
    assert len(calls) == 1


def test_ordered_conditions_work_and_reject_nonnumeric_operands():
    from backend.engine.executor import execute_node
    from backend.schemas.workflows import ConditionNode

    node = ConditionNode.model_validate(
        {
            "id": "check",
            "type": "condition",
            "label": "Threshold",
            "position": {"x": 0, "y": 0},
            "config": {"left": "{{input.amount}}", "right": 100, "operator": "ge"},
        }
    )

    def unexpected_http(*_):
        raise AssertionError("condition called HTTP")

    assert (
        execute_node(
            node,
            {"input": {"amount": 100}},
            unexpected_http,
            None,
            None,
            monotonic() + 5,
        )
        is True
    )
    assert (
        execute_node(
            node,
            {"input": {"amount": 99}},
            unexpected_http,
            None,
            None,
            monotonic() + 5,
        )
        is False
    )
    with pytest.raises(NodeError, match="two numbers"):
        execute_node(
            node,
            {"input": {"amount": "100"}},
            unexpected_http,
            None,
            None,
            monotonic() + 5,
        )


def test_all_business_templates_validate():
    from backend.engine.graph import plan_graph
    from backend.schemas.workflows import WorkflowWrite

    folder = Path(__file__).resolve().parents[2] / "examples/templates"
    for path in sorted(folder.glob("*.json")):
        template = WorkflowWrite.model_validate_json(path.read_text())
        plan_graph(template.definition)
        for node in template.definition.nodes:
            if node.type == "integration":
                assert node.config.connector in CONNECTORS, path.name


def test_legacy_workflow_keys_do_not_grant_direct_file_access(security_client):
    client, _engine = security_client
    bootstrap(client)
    path = f"/api/v1/workspaces/{WORKSPACE_HEADER['X-Workspace-Id']}/api-keys"
    legacy = client.post(path, json={"name": "Legacy", "scopes": ["workflows:read"]})
    assert legacy.status_code == 201, legacy.text
    headers = {**WORKSPACE_HEADER, "Authorization": f"Bearer {legacy.json()['token']}"}
    assert client.get("/api/v1/files", headers=headers).status_code == 403

    reader = client.post(path, json={"name": "Files", "scopes": ["files:read"]})
    assert reader.status_code == 201, reader.text
    headers["Authorization"] = f"Bearer {reader.json()['token']}"
    assert client.get("/api/v1/files", headers=headers).status_code == 200
    assert upload(client, "restricted.csv", b"x", headers).status_code == 403
