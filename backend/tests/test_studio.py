import csv
import io
import json
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook

from backend.engine.executor import NodeError
from backend.integrations.sdk import ConnectorContext, StoredArtifact
from backend.integrations.studio import StudioRun, run_studio
from backend.integrations.studio_source import StudioSource, profile

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def fixture_context(files: dict, output: dict, **options) -> ConnectorContext:
    @contextmanager
    def open_file(identifier):
        with io.BytesIO(files[identifier]) as stream:
            yield stream

    def save_stream(filename, size, stream):
        output[filename] = stream.read()
        assert len(output[filename]) == size
        return StoredArtifact(
            file_id=uuid4(),
            filename=filename,
            size=size,
            media_type="application/octet-stream",
        )

    return ConnectorContext(
        deadline=monotonic() + 180,
        open_file=open_file,
        save_stream=save_stream,
        **options,
    )


@pytest.mark.parametrize("count", [100, 999, 1000, 10000, 100000])
def test_full_csv_input_and_sorted_export(count):
    identifier = uuid4()
    payload = io.StringIO(newline="")
    writer = csv.writer(payload, delimiter=";")
    writer.writerow(["sale_id", "category", "value", "comment"])
    rows = [
        (
            f"{index:06}",
            "Épicerie" if index % 2 else "Hardware",
            index,
            'quoted, "note"' if index % 3 else "",
        )
        for index in range(count)
    ]
    writer.writerows(rows)
    files = {identifier: payload.getvalue().encode("utf-8")}
    assert len(files[identifier]) < 10 * 1024**2
    exported = {}
    context = fixture_context(files, exported)
    source = StudioSource(file_id=identifier, format="csv")
    info = profile(source, context)
    assert info["total"] == count
    assert info["delimiter"] == ";"
    by_name = {column["name"]: column for column in info["columns"]}
    assert by_name["sale_id"]["type"] == "identifier"
    assert set(by_name["category"]["suggestions"]) == {"Épicerie", "Hardware"}
    assert by_name["comment"]["missing"] == (count + 2) // 3
    result = run_studio(
        StudioRun.model_validate(
            {
                "source": source,
                "operations": [
                    {
                        "operation": "sort",
                        "column": "value",
                        "type": "integer",
                        "descending": True,
                    },
                ],
                "output": "csv",
                "filename": "sales.csv",
            }
        ),
        context,
    )
    assert result.input_count == result.output_count == count
    actual = list(csv.reader(io.StringIO(exported["sales.csv"].decode())))
    assert actual[1:] == [[str(value) for value in row] for row in reversed(rows)]


def test_global_join_deduplication_and_grouped_summary():
    financial, lookup = uuid4(), uuid4()
    files = {
        financial: (
            "reference,allocated,requested\n"
            + "".join(f"{i % 1234:06},2,{i}\n" for i in range(10000))
        ).encode(),
        lookup: (
            "cost_center,unit\n"
            + "".join(f"{i:06},{'North' if i % 2 else 'South'}\n" for i in range(1234))
        ).encode(),
    }
    output = {}
    context = fixture_context(files, output)
    config = StudioRun.model_validate(
        {
            "source": {"file_id": financial, "format": "csv"},
            "second": {"file_id": lookup, "format": "csv"},
            "combine": {
                "mode": "left",
                "left_key": "reference",
                "right_key": "cost_center",
            },
            "operations": [
                {"operation": "deduplicate", "columns": ["reference"]},
                {
                    "operation": "calculate",
                    "left": "allocated",
                    "right": "requested",
                    "name": "extended",
                    "operator": "multiply",
                },
                {
                    "operation": "group",
                    "group_by": ["unit"],
                    "measures": [
                        {"operation": "count", "name": "records"},
                        {"operation": "sum", "column": "extended", "name": "sum"},
                    ],
                },
            ],
            "output": "json",
            "filename": "summary.json",
        }
    )
    result = run_studio(config, context)
    assert (result.input_count, result.second_count, result.output_count) == (
        10000,
        1234,
        2,
    )
    expected = {
        name: {
            "unit": name,
            "records": 617,
            "sum": sum(2 * i for i in range(1234) if i % 2 == parity),
        }
        for name, parity in [("North", 1), ("South", 0)]
    }
    assert {row["unit"]: row for row in json.loads(output["summary.json"])} == expected


@pytest.mark.parametrize("format", ["csv", "xlsx"])
def test_first_customer_cleanup_sample_exports_exact_csv(format):
    identifier = uuid4()
    input_path = EXAMPLES / "samples/first-customer-cleanup.csv"
    if format == "csv":
        payload = input_path.read_bytes()
        sheet = None
    else:
        with input_path.open(newline="", encoding="utf-8") as stream:
            records = list(csv.reader(stream))
        workbook = Workbook()
        workbook.active.title = "Empty"
        worksheet = workbook.create_sheet("Customers")
        for record in records:
            worksheet.append(record)
        payload_stream = io.BytesIO()
        workbook.save(payload_stream)
        payload = payload_stream.getvalue()
        sheet = "Customers"
    files = {identifier: payload}
    output = {}
    context = fixture_context(files, output)
    source = StudioSource(file_id=identifier, format=format, sheet=sheet)
    metadata = profile(source, context)
    columns = {column["name"]: column for column in metadata["columns"]}
    assert metadata["total"] == 8
    assert columns["Customer Email"]["missing"] == 1
    assert columns["Lead/source"]["missing"] == 1
    assert "Full name (preferred)" in columns

    operations = [
        {"operation": "normalize", "column": "Customer Email", "normalization": "trim"},
        {
            "operation": "normalize",
            "column": "Customer Email",
            "normalization": "lower",
        },
        {
            "operation": "normalize",
            "column": "Full name (preferred)",
            "normalization": "trim",
        },
        {"operation": "normalize", "column": "Status", "normalization": "trim"},
        {"operation": "normalize", "column": "Status", "normalization": "lower"},
        {
            "operation": "filter",
            "condition": {
                "mode": "all",
                "conditions": [
                    {
                        "column": "Status",
                        "comparison": "eq",
                        "type": "text",
                        "value": "active",
                    }
                ],
            },
        },
        {
            "operation": "filter",
            "condition": {
                "mode": "all",
                "conditions": [
                    {
                        "column": "Customer Email",
                        "comparison": "ne",
                        "type": "text",
                        "value": "",
                    }
                ],
            },
        },
        {"operation": "deduplicate", "columns": ["Customer Email"]},
        {"operation": "select", "columns": ["Customer Email", "Full name (preferred)"]},
    ]
    result = run_studio(
        StudioRun(
            source=source,
            operations=operations,
            output="csv",
            filename="first-customer-cleaned.csv",
        ),
        context,
    )
    assert (result.input_count, result.output_count) == (8, 4)
    expected = (EXAMPLES / "samples/first-customer-cleanup.expected.csv").read_bytes()
    assert output["first-customer-cleaned.csv"] == expected.replace(b"\n", b"\r\n")


def test_header_only_csv_profiles_and_exports_without_records():
    identifier = uuid4()
    output = {}
    source = StudioSource(file_id=identifier, format="csv")
    context = fixture_context({identifier: b"Customer Email,Full Name\r\n"}, output)

    metadata = profile(source, context)
    result = run_studio(
        StudioRun(source=source, output="csv", filename="empty-export.csv"), context
    )

    assert metadata["total"] == 0
    assert [column["name"] for column in metadata["columns"]] == [
        "Customer Email",
        "Full Name",
    ]
    assert (result.input_count, result.output_count) == (0, 0)
    assert output["empty-export.csv"] == b"Customer Email,Full Name\r\n"


def test_xlsx_worksheets_and_json_schema_union_round_trip():
    inventory, students = uuid4(), uuid4()
    book = Workbook()
    book.active.append(["unused"])
    sheet = book.create_sheet("Inventory")
    sheet.append(["stock_code", "quantity", "comment"])
    sheet.append(["00103", 8])
    sheet.append(["00104", 2, "臺北"])
    source = io.BytesIO()
    book.save(source)
    files = {
        inventory: source.getvalue(),
        students: '[{"student_id":"00023","grade":7},{"student_id":"00024","grade":"absent","campus":"École"}]'.encode(),
    }
    output = {}
    context = fixture_context(files, output)
    workbook_source = StudioSource(file_id=inventory, format="xlsx", sheet="Inventory")
    metadata = profile(workbook_source, context)
    assert metadata["sheets"] == ["Sheet", "Inventory"]
    assert metadata["columns"][2]["missing"] == 1
    student_source = StudioSource(file_id=students, format="json")
    assert [
        column["type"] for column in profile(student_source, context)["columns"]
    ] == ["identifier", "mixed", "text"]
    result = run_studio(
        StudioRun(source=student_source, output="xlsx", filename="students.xlsx"),
        context,
    )
    assert result.output_count == 2
    saved = load_workbook(io.BytesIO(output["students.xlsx"]), read_only=True)
    try:
        assert list(saved.active.iter_rows(max_col=3, values_only=True)) == [
            ("student_id", "grade", "campus"),
            ("00023", 7, None),
            ("00024", "absent", "École"),
        ]
    finally:
        saved.close()


@pytest.mark.parametrize(
    "content,reason",
    [
        (b"status,status\na,b\n", "duplicated"),
        (b"status,region\na\n", "Record 1"),
        (b'status,region\n"unfinished,a\n', "could not be read"),
    ],
)
def test_malformed_file_never_publishes_an_artifact(content, reason):
    identifier = uuid4()
    output = {}
    context = fixture_context({identifier: content}, output)
    source = StudioSource(file_id=identifier, format="csv")
    with pytest.raises(NodeError, match=reason):
        run_studio(
            StudioRun(source=source, output="csv", filename="invalid.csv"), context
        )
    assert not output


def test_cancelled_job_discards_export():
    identifier = uuid4()
    output = {}
    events = []

    def progress(phase, count, total):
        events.append((phase, count, total))

    context = fixture_context(
        {identifier: b"id\n" + b"001\n" * 2048},
        output,
        progress=progress,
        cancelled=lambda: any(count >= 512 for _, count, _ in events),
    )
    source = StudioSource(file_id=identifier, format="csv")
    with pytest.raises(NodeError, match="cancelled"):
        run_studio(
            StudioRun(source=source, output="csv", filename="cancelled.csv"), context
        )
    assert not output


def test_studio_preview_routes_use_workspace_source(security_client):
    from conftest import WORKSPACE_HEADER, bootstrap

    client, _ = security_client
    bootstrap(client)
    data = b"region,status\nNorth,active\nSouth,inactive\n"
    upload = client.post(
        "/api/v1/files/raw?filename=customers.csv",
        headers={**WORKSPACE_HEADER, "Content-Type": "application/octet-stream"},
        content=data,
    )
    assert upload.status_code == 201, upload.text
    config = {
        "source": {"file_id": upload.json()["id"], "format": "csv"},
        "operations": [
            {
                "operation": "filter",
                "condition": {
                    "conditions": [
                        {"column": "status", "comparison": "eq", "value": "active"}
                    ],
                },
            }
        ],
    }
    preview = client.post(
        "/api/v1/files/studio/preview", headers=WORKSPACE_HEADER, json=config
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["rows"] == [["North", "active"]]


def test_financial_summaries_and_spreadsheet_export_values():
    identifier = uuid4()
    data = b"amount,note\n-1.25,=1+1\n0.1,plain\n0.2,another\n"
    output = {}
    context = fixture_context({identifier: data}, output)
    source = StudioSource(file_id=identifier, format="csv")
    run_studio(StudioRun(source=source, output="csv", filename="ledger.csv"), context)
    assert output["ledger.csv"].startswith(b"amount,note\r\n-1.25,'=1+1\r\n")
    run_studio(StudioRun(source=source, output="xlsx", filename="ledger.xlsx"), context)
    workbook = load_workbook(io.BytesIO(output["ledger.xlsx"]), read_only=True)
    try:
        assert workbook.active["B2"].value == "=1+1"
        assert workbook.active["B2"].data_type == "s"
    finally:
        workbook.close()
    config = StudioRun.model_validate(
        {
            "source": source,
            "operations": [
                {
                    "operation": "group",
                    "measures": [
                        {"name": "total", "operation": "sum", "column": "amount"},
                    ],
                }
            ],
            "output": "json",
            "filename": "ledger-total.json",
        }
    )
    run_studio(config, context)
    assert json.loads(output["ledger-total.json"]) == [{"total": -0.95}]


def test_empty_first_sheet_still_allows_worksheet_selection(security_client):
    from conftest import WORKSPACE_HEADER, bootstrap

    client, _ = security_client
    bootstrap(client)
    workbook = Workbook()
    actual = workbook.create_sheet("Orders")
    actual.append(["customer", "product"])
    actual.append(["Camille", "Mètre"])
    binary = io.BytesIO()
    workbook.save(binary)
    upload = client.post(
        "/api/v1/files/raw?filename=orders.xlsx",
        headers={**WORKSPACE_HEADER, "Content-Type": "application/octet-stream"},
        content=binary.getvalue(),
    )
    assert upload.status_code == 201
    identifier = upload.json()["id"]
    profile_body = {"file_id": identifier, "format": "xlsx"}
    missing = client.post(
        "/api/v1/files/studio/profile", headers=WORKSPACE_HEADER, json=profile_body
    )
    assert missing.status_code == 422
    sheets = client.get(
        f"/api/v1/files/studio/worksheets/{identifier}", headers=WORKSPACE_HEADER
    )
    assert sheets.json() == {"sheets": ["Sheet", "Orders"]}
    selected = client.post(
        "/api/v1/files/studio/profile",
        headers=WORKSPACE_HEADER,
        json={**profile_body, "sheet": "Orders"},
    )
    assert selected.json()["rows"] == [["Camille", "Mètre"]]
