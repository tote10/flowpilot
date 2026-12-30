import csv
import io
from base64 import b64decode, b64encode
from time import monotonic
from uuid import UUID

import pytest
from conftest import WORKSPACE_HEADER, bootstrap
from sqlalchemy.orm import Session
from test_workflows import edge, node

from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext
from backend.services.executions import run_execution


@pytest.mark.parametrize("kind", ["csv", "excel"])
def test_file_connector_roundtrip_sanitizes_formulas(kind):
    context = ConnectorContext(monotonic() + 5)
    rows = [["company", "count"], ["Acme", 7], ["=1+1", 0]]
    written = CONNECTORS[f"{kind}.write"].invoke({"rows": rows}, context)
    assert b64decode(written["content"])
    parsed = CONNECTORS[f"{kind}.read"].invoke({"content": written["content"]}, context)
    assert parsed["rows"][0] == rows[0]
    assert parsed["rows"][1][0] == "Acme"
    assert parsed["rows"][1][1] == ("7" if kind == "csv" else 7)
    assert parsed["rows"][2][0] == "'=1+1"


def test_file_connector_rejects_invalid_file_and_oversized_rows():
    context = ConnectorContext(monotonic() + 5)
    with pytest.raises(NodeError, match="valid base64"):
        CONNECTORS["csv.read"].invoke({"content": "%%%badbase64"}, context)
    with pytest.raises(NodeError, match="columns"):
        CONNECTORS["excel.write"].invoke({"rows": [[1] * 51]}, context)


def test_json_read_supports_more_than_legacy_row_limit():
    file_id = UUID("00000000-0000-0000-0000-000000000125")
    payload = (
        "[" + ",".join('{"id":' + str(number) + "}" for number in range(1_001)) + "]"
    ).encode()
    context = ConnectorContext(
        monotonic() + 10,
        read_file=lambda requested: payload if requested == file_id else None,
    )

    result = CONNECTORS["json.read"].invoke({"file_id": str(file_id)}, context)

    assert len(result["rows"]) == 1_002
    assert result["rows"][0] == ["id"]
    assert result["rows"][-1] == [1_000]


def test_json_read_supports_more_than_legacy_column_limit():
    import json

    file_id = UUID("00000000-0000-0000-0000-000000000126")
    record = {f"column_{number}": number for number in range(51)}
    payload = json.dumps([record]).encode()
    context = ConnectorContext(
        monotonic() + 5,
        read_file=lambda requested: payload if requested == file_id else None,
    )

    result = CONNECTORS["json.read"].invoke({"file_id": str(file_id)}, context)

    assert len(result["rows"][0]) == 51
    assert result["rows"][1][-1] == 50


def test_csv_read_supports_large_bounded_tables():
    file_id = UUID("00000000-0000-0000-0000-000000000123")
    payload = ("id\n" + "".join(f"{number}\n" for number in range(10_000))).encode()
    context = ConnectorContext(
        monotonic() + 10,
        read_file=lambda requested: payload if requested == file_id else None,
    )
    result = CONNECTORS["csv.read"].invoke({"file_id": str(file_id)}, context)
    assert len(result["rows"]) == 10_001
    assert result["rows"][0] == ["id"]
    assert result["rows"][-1] == ["9999"]

    wide_header = ",".join(f"column_{number}" for number in range(51))
    wide_row = ",".join(str(number) for number in range(51))
    wide_file = UUID("00000000-0000-0000-0000-000000000124")
    wide_payload = f"{wide_header}\n{wide_row}\n".encode()
    wide_context = ConnectorContext(
        monotonic() + 5,
        read_file=lambda requested: wide_payload if requested == wide_file else None,
    )
    wide = CONNECTORS["csv.read"].invoke({"file_id": str(wide_file)}, wide_context)
    assert len(wide["rows"][0]) == 51
    assert wide["rows"][1][-1] == "50"

    cleaned = CONNECTORS["table.clean"].invoke(
        {"rows": result["rows"], "deduplicate_by": ["id"]}, context
    )
    assert len(cleaned["rows"]) == 10_001
    exported = CONNECTORS["csv.write"].invoke({"rows": cleaned["rows"]}, context)
    assert b"9999" in b64decode(exported["content"])

    wide_cleaned = CONNECTORS["table.clean"].invoke(
        {"rows": wide["rows"]}, wide_context
    )
    assert len(wide_cleaned["rows"][0]) == 51
    wide_export = CONNECTORS["csv.write"].invoke(
        {"rows": wide_cleaned["rows"]}, wide_context
    )
    wide_rows = list(
        csv.reader(io.StringIO(b64decode(wide_export["content"]).decode()))
    )
    assert len(wide_rows[0]) == len(wide_rows[1]) == 51


@pytest.mark.parametrize(
    ("key", "secret", "params", "field"),
    [
        (
            "slack.send",
            "https://hooks.slack.com/services/T1/B1/demo-secret",
            {"text": "hello"},
            "text",
        ),
        (
            "discord.send",
            "https://discord.com/api/webhooks/123/demo-secret",
            {"text": "hello"},
            "content",
        ),
        (
            "telegram.send",
            "123:demo-secret-sample-token",
            {"chat_id": "42", "text": "hello"},
            "text",
        ),
    ],
)
def test_messaging_protocol_with_local_transport(key, secret, params, field):
    requests = []

    def transport(config, payload, url):
        requests.append((config.method, payload, url))
        return {"status": 200, "body": "local response"}

    context = ConnectorContext(monotonic() + 5, secret, transport)
    assert CONNECTORS[key].invoke(params, context) == {"accepted": True}
    method, payload, target = requests[0]
    assert (
        method == "POST" and payload[field] == "hello" and target.startswith("https://")
    )


def test_smtp_uses_installed_tls_relay_and_workspace_login(monkeypatch):
    calls = []

    class Relay:
        def __init__(self, host, port, **kwargs):
            calls.append(("open", host, port, "context" in kwargs))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def login(self, user, password):
            calls.append(("login", user, password))

        def send_message(self, message):
            calls.append(("send", message["To"], message["Subject"]))

    monkeypatch.setattr("backend.integrations.messaging.smtplib.SMTP_SSL", Relay)
    result = CONNECTORS["smtp.send"].invoke(
        {
            "sender": "billing@example.test",
            "recipient": "user@example.test",
            "subject": "Receipt",
            "text": "Hello",
        },
        ConnectorContext(
            monotonic() + 5,
            '{"username":"billing","password":"local-test"}',
            smtp_host="smtp.example.test",
        ),
    )
    assert result == {"accepted": True}
    assert calls == [
        ("open", "smtp.example.test", 465, True),
        ("login", "billing", "local-test"),
        ("send", "user@example.test", "Receipt"),
    ]


def test_csv_workflow_runs_through_real_api_and_execution_service(security_client):
    client, engine = security_client
    bootstrap(client)
    assert "csv.read" in {
        item["key"] for item in client.get("/api/v1/connectors").json()
    }
    created = client.post(
        "/api/v1/workflows",
        headers=WORKSPACE_HEADER,
        json={
            "name": "Read orders",
            "definition": {
                "nodes": [
                    node("trigger", "trigger"),
                    node(
                        "decode",
                        "integration",
                        {
                            "connector": "csv.read",
                            "params": {"content": "{{input.content}}"},
                        },
                    ),
                ],
                "edges": [edge("trigger", "decode")],
            },
        },
    )
    assert created.status_code == 201, created.text
    execution = client.post(
        f"/api/v1/workflows/{created.json()['id']}/run",
        headers=WORKSPACE_HEADER,
        json={"input": {"content": b64encode(b"Company,Revenue\nAcme,7\n").decode()}},
    )
    assert execution.status_code == 202, execution.text
    execution_id = execution.json()["id"]
    with Session(engine) as session:
        run_execution(session, UUID(execution_id), [])
    result = client.get(
        f"/api/v1/executions/{execution_id}", headers=WORKSPACE_HEADER
    ).json()
    assert result["status"] == "succeeded", result
    assert result["steps"][1]["output"] == {
        "rows": [["Company", "Revenue"], ["Acme", "7"]]
    }


def test_pdf_generation_and_text_extraction():
    context = ConnectorContext(monotonic() + 5)
    document = CONNECTORS["pdf.generate"].invoke(
        {"title": "Invoice", "text": "Total: 120 USD"}, context
    )
    assert b64decode(document["content"]).startswith(b"%PDF-")
    extracted = CONNECTORS["pdf.extract"].invoke(
        {"content": document["content"]}, context
    )
    assert "Total: 120 USD" in extracted["pages"][0]
    with pytest.raises(NodeError):
        CONNECTORS["pdf.extract"].invoke(
            {"content": b64encode(b"Invalid PDF").decode()}, context
        )


def test_mysql_connector_uses_parameter_binding_and_read_only(monkeypatch):
    calls = []

    class Database:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def cursor(self):
            return self

        def execute(self, statement, params=()):
            calls.append((statement, params))

        def __iter__(self):
            return iter([("Order 4", 112)])

    def connect(**kwargs):
        assert kwargs["ssl_verify_identity"] is True
        return Database()

    monkeypatch.setattr("backend.integrations.sql.pymysql.connect", connect)
    rows = CONNECTORS["mysql.read_rows"].invoke(
        {
            "table": "orders",
            "columns": ["ref", "total"],
            "where": {"column": "ref", "value": "Order 4"},
        },
        ConnectorContext(
            monotonic() + 5,
            '{"username":"reader","password":"local-test","database":"warehouse"}',
            mysql=("mysql.example.test", 3306, True),
        ),
    )
    assert rows == {"columns": ["ref", "total"], "rows": [["Order 4", 112]]}
    assert calls[1] == ("START TRANSACTION READ ONLY", ())
    assert calls[2] == (
        "SELECT `ref`, `total` FROM `orders` WHERE `ref` = %s LIMIT %s",
        ("Order 4", 100),
    )


def test_google_sheets_and_ai_provider_protocols_against_fake_transport():
    calls = []

    def send(config, payload, url, token):
        calls.append((config.method, payload, url, token))
        if "/chat/completions" in url:
            return {"body": {"choices": [{"message": {"content": "result"}}]}}
        if ":append" in url:
            return {"body": {"updates": {"updatedRows": 1}}}
        return {"body": {"values": [["example"]]}}

    sheet = ConnectorContext(monotonic() + 5, "mock-sheet-token", authorized_http=send)
    params = {"spreadsheet_id": "spreadsheet_123", "cell_range": "Orders!A1:B2"}
    assert CONNECTORS["google_sheets.read"].invoke(params, sheet) == {
        "rows": [["example"]]
    }
    assert CONNECTORS["google_sheets.append"].invoke(
        {**params, "rows": [["example"]]}, sheet
    ) == {"updated_rows": 1}
    ai = ConnectorContext(
        monotonic() + 5,
        '{"origin":"https://provider.example.test","api_key":"mock-ai-token"}',
        authorized_http=send,
    )
    assert CONNECTORS["ai.complete"].invoke(
        {"model": "example", "prompt": "Summarize"}, ai
    ) == {"text": "result"}
    assert calls[0] == (
        "GET",
        None,
        "https://sheets.googleapis.com/v4/spreadsheets/spreadsheet_123/values/Orders%21A1%3AB2",
        "mock-sheet-token",
    )
    assert calls[1][2].endswith(":append?valueInputOption=RAW")
    assert calls[2][1]["messages"] == [{"role": "user", "content": "Summarize"}]


def test_google_sheets_refresh_uses_fixed_form_endpoint_and_ephemeral_access_token():
    calls = []

    def refresh(url, fields):
        calls.append((url, fields))
        return {"body": {"access_token": "test-new-access", "token_type": "Bearer"}}

    def send(config, body, url, token):
        assert token == "test-new-access"
        assert url.startswith("https://sheets.googleapis.com/")
        return {"body": {"values": [["name"], ["Acme"]]}}

    context = ConnectorContext(
        monotonic() + 5,
        '{"client_id":"fixture","client_secret":"test-only","refresh_token":"test-refresh"}',
        authorized_http=send,
        form_http=refresh,
    )
    params = {"spreadsheet_id": "test_sheet_id", "cell_range": "Sheet1!A1:A4"}
    assert CONNECTORS["google_sheets.read"].invoke(params, context) == {
        "rows": [["name"], ["Acme"]]
    }
    assert calls == [
        (
            "https://oauth2.googleapis.com/token",
            {
                "grant_type": "refresh_token",
                "client_id": "fixture",
                "client_secret": "test-only",
                "refresh_token": "test-refresh",
            },
        )
    ]

    def denied(url, fields):
        raise NodeError("simulated secret provider message", retryable=True)

    denied_context = ConnectorContext(monotonic() + 5, context.secret, form_http=denied)
    with pytest.raises(
        NodeError, match="^Google access token refresh failed$"
    ) as error:
        CONNECTORS["google_sheets.read"].invoke(params, denied_context)
    assert error.value.retryable


def test_smtp_attachment_is_read_by_file_id_and_sent_as_attachment(monkeypatch):
    from uuid import uuid4

    file_id = uuid4()
    sent = []

    class Relay:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def login(self, *_args):
            pass

        def send_message(self, message):
            sent.extend(message.iter_attachments())

    def read_file(requested):
        assert requested == file_id
        return b"email,count\ncustomer@example.test,2\n"

    monkeypatch.setattr("backend.integrations.messaging.smtplib.SMTP_SSL", Relay)
    context = ConnectorContext(
        monotonic() + 5,
        '{"username":"fixture","password":"test-only"}',
        smtp_host="smtp.example.test",
        read_file=read_file,
    )
    params = {
        "sender": "automation@example.test",
        "recipient": "receiver@example.test",
        "subject": "Daily report",
        "text": "See attachment.",
        "attachments": [{"file_id": str(file_id), "filename": "report.csv"}],
    }
    assert CONNECTORS["smtp.send"].invoke(params, context) == {"accepted": True}
    assert len(sent) == 1
    assert sent[0].get_filename() == "report.csv"
    assert sent[0].get_content() == read_file(file_id)


def test_smtp_starttls_verification_does_not_send_mail(monkeypatch):
    events = []

    class Relay:
        def __init__(self, host, port, *, timeout):
            assert host == "relay.example.test"
            assert port == 587 and timeout > 0

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def ehlo(self):
            events.append("ehlo")

        def starttls(self, *, context):
            assert context.check_hostname
            events.append("tls")

        def login(self, username, password):
            assert (username, password) == ("operator", "test-only")
            events.append("login")

    monkeypatch.setattr("backend.core.smtp.smtplib.SMTP", Relay)
    result = CONNECTORS["smtp.verify"].invoke(
        {},
        ConnectorContext(
            deadline=monotonic() + 10,
            secret='{"username":"operator","password":"test-only"}',
            smtp_host="relay.example.test",
            smtp_port=587,
            smtp_tls_mode="starttls",
        ),
    )
    assert result == {"verified": True}
    assert events == ["ehlo", "tls", "ehlo", "login"]
