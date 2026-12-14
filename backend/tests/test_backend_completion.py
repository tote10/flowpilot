import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from time import monotonic
from uuid import UUID

import pytest
from conftest import WORKSPACE_HEADER, bootstrap
from openpyxl import load_workbook
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext
from backend.models.files import WorkspaceFile, WorkspaceFileChunk
from backend.services.executions import collect_pending, run_execution

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
CATALOG = json.loads((EXAMPLES / "template-catalog.json").read_text())
BASE = "/api/v1"


def binary(client, name, content, headers=WORKSPACE_HEADER):
    return client.post(
        BASE + "/files/raw",
        params={"filename": name},
        headers={**headers, "Content-Type": "application/octet-stream"},
        content=content,
    )


def test_binary_roundtrip_limits_isolation_and_chunk_cleanup(security_client):
    client, engine = security_client
    bootstrap(client)
    data = b"x" * (10 * 1024**2)
    settings = client.app.state.settings
    assert client.get(BASE + "/files/limits", headers=WORKSPACE_HEADER).json()[
        "max_bytes"
    ] == len(data)
    uploaded = binary(
        client, "report.csv", (data[i : i + 65536] for i in range(0, len(data), 65536))
    )
    assert uploaded.status_code == 201, uploaded.text
    identifier = UUID(uploaded.json()["id"])
    path = BASE + f"/files/{identifier}"
    assert client.get(path + "/metadata", headers=WORKSPACE_HEADER).json()[
        "size"
    ] == len(data)
    with client.stream("GET", path, headers=WORKSPACE_HEADER) as received:
        digest = sha256()
        for chunk in received.iter_bytes():
            digest.update(chunk)
        assert digest.digest() == sha256(data).digest()
    other = client.post(BASE + "/workspaces", json={"name": "Other"}).json()["id"]
    assert client.get(path, headers={"X-Workspace-Id": other}).status_code == 404
    assert binary(client, "fake.pdf", b"not a pdf").status_code == 422
    assert binary(client, "fake.xlsx", b"not a zip").status_code == 422
    assert binary(client, "fake.exe", b"x").status_code == 422
    assert binary(client, "too-big.csv", (data, b"x")).status_code == 413
    client.app.state.settings = settings.model_copy(
        update={"file_workspace_bytes": len(data)}
    )
    assert binary(client, "quota.csv", b"x").status_code == 422
    with Session(engine) as session:
        assert (
            session.scalar(select(func.count()).select_from(WorkspaceFileChunk)) == 40
        )
        session.execute(
            update(WorkspaceFile)
            .where(WorkspaceFile.id == identifier)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        session.commit()
        collect_pending(session, datetime.now(UTC))
        assert session.get(WorkspaceFile, identifier) is None
        assert session.scalar(select(func.count()).select_from(WorkspaceFileChunk)) == 0


def test_dashboard_is_paginated_and_schedules_use_published_version(security_client):
    client, _ = security_client
    bootstrap(client)
    template = json.loads((EXAMPLES / "templates/order-priority.json").read_text())
    ids = []
    for name in ["Order % Alpha", "Order Beta"]:
        created = client.post(
            BASE + "/workflows",
            headers=WORKSPACE_HEADER,
            json={
                **template,
                "name": name,
                "schedule_seconds": 60,
                "timeout_seconds": 180,
            },
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["id"])
    summary = client.get(
        BASE + "/workflows/summaries", params={"limit": 1}, headers=WORKSPACE_HEADER
    ).json()
    assert len(summary["items"]) == 1 and summary["has_more"]
    assert "definition" not in summary["items"][0]
    assert (
        len(
            client.get(
                BASE + "/workflows/summaries",
                params={"q": "%"},
                headers=WORKSPACE_HEADER,
            ).json()["items"]
        )
        == 1
    )
    draft = client.put(
        BASE + f"/workflows/{ids[0]}/draft",
        headers=WORKSPACE_HEADER,
        json={**template, "name": "Order % Alpha", "schedule_seconds": 120},
    )
    assert draft.status_code == 200, draft.text
    schedules = client.get(BASE + "/schedules", headers=WORKSPACE_HEADER).json()
    assert {item["schedule_seconds"] for item in schedules["items"]} == {60}
    client.post(
        BASE + f"/workflows/{ids[0]}/run",
        headers=WORKSPACE_HEADER,
        json={"input": {"order_id": "O-101", "priority": "normal"}},
    )
    summaries = client.get(
        BASE + "/workflows/summaries", headers=WORKSPACE_HEADER, params={"sort": "name"}
    ).json()["items"]
    assert [item["id"] for item in summaries] == ids
    assert summaries[0]["last_execution_status"] == "queued"
    assert summaries[0]["last_execution_id"]
    assert summaries[1]["last_execution_id"] is None
    publish = client.post(
        BASE + f"/workflows/{ids[0]}/publish",
        headers=WORKSPACE_HEADER,
        params={"expected_version": 1},
    )
    assert publish.status_code == 409
    stale = client.put(
        BASE + f"/workflows/{ids[0]}/draft",
        headers=WORKSPACE_HEADER,
        params={"expected_version": 1},
        json=template,
    )
    assert stale.status_code == 409
    history = client.get(
        BASE + "/executions", headers=WORKSPACE_HEADER, params={"status": "queued"}
    ).json()
    assert len(history["items"]) == 1 and "input" not in history["items"][0]
    workspace = WORKSPACE_HEADER["X-Workspace-Id"]
    assert (
        client.get(BASE + f"/workspaces/{workspace}/stats").json()["executions"][
            "queued"
        ]
        == 1
    )
    other = client.post(BASE + "/workspaces", json={"name": "Other"}).json()["id"]
    assert (
        client.get(BASE + "/executions", headers={"X-Workspace-Id": other}).json()[
            "items"
        ]
        == []
    )


def test_unicode_and_windowed_documents():
    context = ConnectorContext(
        monotonic() + 8,
        pdf_font_path=str(files("reportlab").joinpath("fonts", "Vera.ttf")),
    )
    generated = CONNECTORS["pdf.generate"].invoke(
        {"title": "Café", "text": "Noël et crème"}, context
    )
    assert (
        "Noël et crème"
        in CONNECTORS["pdf.extract"].invoke({"content": generated["content"]}, context)[
            "pages"
        ][0]
    )
    from base64 import b64encode

    body = "customer,amount\n" + "".join(f"Order {n},{n}\n" for n in range(2200))
    result = CONNECTORS["csv.read"].invoke(
        {
            "content": b64encode(body.encode()).decode(),
            "header": True,
            "offset": 1200,
            "limit": 2,
        },
        context,
    )
    assert result["rows"] == [
        ["customer", "amount"],
        ["Order 1200", "1200"],
        ["Order 1201", "1201"],
    ]
    with pytest.raises(NodeError, match="valid UTF-8 CSV"):
        CONNECTORS["csv.read"].invoke({"content": "AGEs/w=="}, context)
    with pytest.raises(NodeError, match="supported XLSX"):
        CONNECTORS["excel.read"].invoke({"content": "Ym9ndXM="}, context)


def test_table_filter_sort_and_group():
    context = ConnectorContext(monotonic() + 5)
    rows = [["team", "amount"], ["A", 5], ["A", 3], ["B", 12], ["A", None]]
    clean = CONNECTORS["table.clean"].invoke(
        {
            "rows": rows[:-1],
            "filters": [{"column": "amount", "operator": "ge", "value": 5}],
            "sort": [{"column": "amount", "descending": True}],
        },
        context,
    )
    assert clean["rows"] == [["team", "amount"], ["B", 12], ["A", 5]]
    report = CONNECTORS["table.group"].invoke(
        {
            "rows": rows,
            "group_by": ["team"],
            "measures": [
                {"name": "total", "operation": "sum", "column": "amount"},
                {"name": "items", "operation": "count"},
            ],
        },
        context,
    )
    assert report["rows"] == [["team", "total", "items"], ["A", 8, 3], ["B", 12, 1]]
    with pytest.raises(NodeError, match="Convert the column first"):
        CONNECTORS["table.group"].invoke(
            {
                "rows": [["amount"], ["12"]],
                "measures": [{"name": "sum", "operation": "sum", "column": "amount"}],
            },
            context,
        )


@pytest.mark.parametrize("entry", CATALOG, ids=lambda item: item["id"])
def test_catalog_templates_run_through_final_steps(entry, security_client, monkeypatch):
    client, engine = security_client
    bootstrap(client)
    settings = client.app.state.settings.model_copy(
        update={
            "postgres_connector_host": "fixture.example.test",
            "ocr_endpoint": "http://ocr.example.test/ocr",
        }
    )
    key = entry["id"]
    detail = client.get(BASE + "/templates/" + key).json()
    assert detail["expected"] == entry["expected"]
    template = detail["workflow"]
    inputs = entry["sample_input"].copy()
    for binding in entry["files"]:
        sample = client.get(BASE + f"/templates/{key}/samples/{binding['sample']}")
        assert sample.status_code == 200
        response = binary(client, binding["sample"], sample.content)
        assert response.status_code == 201, response.text
        inputs[binding["input"]] = response.json()["id"]

    secrets = {
        "smtp_login": '{"username":"relay","password":"test-only"}',
        "postgres_login": '{"username":"reader","password":"test-only","database":"fixture"}',
        "google_sheets_oauth": "fixture-token",
    }
    workspace = WORKSPACE_HEADER["X-Workspace-Id"]
    for credential in entry["credentials"]:
        response = client.post(
            BASE + f"/workspaces/{workspace}/credentials",
            json={
                "name": credential["kind"],
                "kind": credential["kind"],
                "secret": secrets[credential["kind"]],
            },
        )
        assert response.status_code == 201, response.text
        for node in template["definition"]["nodes"]:
            if node["id"] == credential["node_id"]:
                node["config"]["credential_id"] = response.json()["id"]

    calls = []

    class ConnectorFixture:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def cursor(self, **_kwargs):
            return self

        def execute(self, *_args):
            pass

        def __iter__(self):
            return iter([("O-101", 1240.50)])

        def login(self, *_args):
            pass

        def send_message(self, message):
            calls.append(("smtp", message))

    def transport(config, body, url, **kwargs):
        calls.append((config.method, body))
        if ":append" in url:
            assert body == {"values": [["O-101", 1240.50]]}
            return {"body": {"updates": {"updatedRows": 1}}}
        if url.endswith("/health"):
            return {"status": 503}
        if "/ocr?" in url:
            assert kwargs["binary"].read(5) == b"%PDF-"
            return {
                "body": {
                    "pages": ["Invoice Number: INV-1042\nGrand Total: 1,240.50 USD"]
                }
            }
        return {"status": 200, "body": {"ok": True}}

    monkeypatch.setattr("backend.integrations.sql.psycopg.connect", ConnectorFixture)
    monkeypatch.setattr(
        "backend.integrations.messaging.smtplib.SMTP_SSL", ConnectorFixture
    )
    monkeypatch.setattr("backend.services.executions.request_http", transport)
    created = client.post(BASE + "/workflows", headers=WORKSPACE_HEADER, json=template)
    assert created.status_code == 201, created.text
    execution = client.post(
        BASE + f"/workflows/{created.json()['id']}/run",
        headers=WORKSPACE_HEADER,
        json={"input": inputs},
    )
    assert execution.status_code == 202, execution.text
    identifier = execution.json()["id"]
    with Session(engine) as session:
        run_execution(session, UUID(identifier), [], settings=settings)
    details = client.get(
        BASE + f"/executions/{identifier}", headers=WORKSPACE_HEADER
    ).json()
    assert details["status"] == "succeeded", details
    output = [
        step["output"] for step in details["steps"] if step["status"] == "succeeded"
    ][-1]
    if key in {"process-invoice", "process-scanned-invoice"}:
        assert output == {
            "reference": "INV-1042",
            "amount": "1240.50",
            "currency": "USD",
        }
    elif key == "invoice-summary":
        from io import BytesIO

        from pypdf import PdfReader

        response = client.get(
            BASE + f"/files/{output['file_id']}", headers=WORKSPACE_HEADER
        )
        assert response.status_code == 200
        assert output["filename"] == "invoice-summary.pdf"
        pages = PdfReader(BytesIO(response.content)).pages
        assert len(pages) == 1
        assert "Invoice summary Invoice Total Currency INV-1042 1240.50 USD" in (
            " ".join(pages[0].extract_text().split())
        )
    elif key in {"clean-csv", "clean-excel"}:
        from io import BytesIO

        file = client.get(
            BASE + f"/files/{output['file_id']}", headers=WORKSPACE_HEADER
        ).content
        if key == "clean-csv":
            assert file == b"email,name\r\nada@example.test,Ada\r\n"
        else:
            assert [row[0] for row in load_workbook(BytesIO(file)).active.values] == [
                "order_id",
                "O-101",
                "O-102",
                "O-103",
            ]
    elif key == "extract-email":
        assert output["attachments"][0]["filename"] == "customers.csv"
    elif key == "extract-document":
        assert "INV-1042" in output["pages"][0]
    elif key == "invoice-register":
        from base64 import b64decode
        from io import BytesIO

        assert list(
            load_workbook(BytesIO(b64decode(output["content"]))).active.values
        ) == [("INV-1042", "Example Trading", 1240.5)]
    elif key == "order-priority":
        assert output["queue"] == "expedite"
    elif key == "database-to-spreadsheet":
        assert output == {"updated_rows": 1}
    elif key == "customer-sync":
        assert calls == [("PUT", inputs)]
    else:
        assert output == {"accepted": True}
        sent = [value for method, value in calls if method == "smtp"]
        assert len(sent) == 1
        if key == "daily-business-report":
            assert (
                next(sent[0].iter_attachments()).get_filename() == "daily-orders.xlsx"
            )


def test_frontend_collections_are_registered_before_resource_routes(security_client):
    client, _ = security_client
    bootstrap(client)
    workspace = WORKSPACE_HEADER["X-Workspace-Id"]
    endpoints = {
        f"/workspaces/{workspace}/stats": "workflows",
        "/workflows/summaries": "items",
        "/templates": None,
        "/files": None,
        "/files/limits": "max_bytes",
        "/executions": "items",
        "/schedules": "items",
    }
    for route, field in endpoints.items():
        response = client.get(BASE + route, headers=WORKSPACE_HEADER)
        assert response.status_code == 200, (route, response.text)
        data = response.json()
        if field is not None:
            assert field in data
        elif route == "/templates":
            assert [item["id"] for item in data] == [item["id"] for item in CATALOG]
        else:
            assert isinstance(data, list)


def test_ocr_schema_defaults_to_english_and_preserves_saved_english():
    from pydantic import ValidationError

    from backend.integrations.pdf import Scan

    source = {"content": "JVBERi0="}
    assert Scan.model_validate(source).pages == [1]
    assert Scan.model_validate({**source, "languages": ["eng"]}).pages == [1]
    assert "languages" not in Scan.model_json_schema()["properties"]
    with pytest.raises(ValidationError):
        Scan.model_validate({**source, "languages": ["deu"]})
