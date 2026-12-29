import codecs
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


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_explicit_csv_delimiter_overrides_detection(delimiter):
    identifier = uuid4()
    content = f"first{delimiter}second\nleft{delimiter}right\n".encode()
    source = StudioSource(file_id=identifier, format="csv", delimiter=delimiter)

    metadata = profile(source, fixture_context({identifier: content}, {}))

    assert metadata["delimiter"] == delimiter
    assert [column["name"] for column in metadata["columns"]] == ["first", "second"]
    assert metadata["rows"] == [["left", "right"]]


def test_explicit_delimiter_resolves_an_ambiguous_sample_and_single_column_is_supported():
    ambiguous_id, single_id = uuid4(), uuid4()
    files = {
        ambiguous_id: b"first,second;code\nAda,North;A1\n",
        single_id: b"customer\nAda\nBob\n",
    }
    comma = profile(
        StudioSource(file_id=ambiguous_id, format="csv", delimiter=","),
        fixture_context(files, {}),
    )
    semicolon = profile(
        StudioSource(file_id=ambiguous_id, format="csv", delimiter=";"),
        fixture_context(files, {}),
    )
    single = profile(
        StudioSource(file_id=single_id, format="csv"), fixture_context(files, {})
    )

    assert [column["name"] for column in comma["columns"]] == ["first", "second;code"]
    assert [column["name"] for column in semicolon["columns"]] == [
        "first,second",
        "code",
    ]
    assert [column["name"] for column in single["columns"]] == ["customer"]
    assert single["delimiter"] == ","


def test_csv_short_rows_are_padded_blank_lines_skipped_and_trailing_empty_fields_kept():
    identifier = uuid4()
    output = {}
    context = fixture_context(
        {identifier: b"id,name,note\n1,Ada,\n\n2,Bob,\n3,Li\n"}, output
    )
    source = StudioSource(file_id=identifier, format="csv")

    result = run_studio(
        StudioRun(source=source, output="json", filename="ragged.json"), context
    )

    assert result.input_count == result.output_count == 3
    assert json.loads(output["ragged.json"]) == [
        {"id": "1", "name": "Ada", "note": ""},
        {"id": "2", "name": "Bob", "note": ""},
        {"id": "3", "name": "Li", "note": None},
    ]


def test_csv_extra_field_reports_record_number_and_does_not_export():
    identifier = uuid4()
    output = {}
    context = fixture_context({identifier: b"id,name\n1,Ada,\n"}, output)
    source = StudioSource(file_id=identifier, format="csv")

    with pytest.raises(
        NodeError, match=r"Record 1 contains 3 values; expected at most 2 columns"
    ):
        run_studio(StudioRun(source=source, output="csv", filename="bad.csv"), context)

    assert not output


def test_studio_retains_configured_last_duplicate_after_filter_and_trim():
    identifier = uuid4()
    output = {}
    content = (
        b"client_ref,display name,lifecycle\n"
        b"A-1,First active, active \n"
        b"B-2,Bob,active\n"
        b"A-1, Last active ,active\n"
        b"C-3,Inactive,inactive\n"
    )
    result = run_studio(
        StudioRun(
            source=StudioSource(file_id=identifier, format="csv"),
            trim_text=True,
            operations=[
                {
                    "operation": "filter",
                    "condition": {
                        "conditions": [
                            {
                                "column": "lifecycle",
                                "comparison": "eq",
                                "type": "text",
                                "value": "active",
                            }
                        ]
                    },
                },
                {"operation": "require", "columns": ["client_ref"]},
                {
                    "operation": "deduplicate",
                    "columns": ["client_ref"],
                    "keep": "last",
                },
                {"operation": "select", "columns": ["client_ref", "display name"]},
            ],
            output="csv",
            filename="configured.csv",
        ),
        fixture_context({identifier: content}, output),
    )

    assert (result.input_count, result.output_count) == (4, 2)
    assert output["configured.csv"] == (
        b"client_ref,display name\r\nB-2,Bob\r\nA-1,Last active\r\n"
    )


def test_studio_processes_ten_thousand_rows_and_more_than_fifty_columns_deterministically():
    identifier = uuid4()
    headers = [f"field_{index}" for index in range(51)]
    source_buffer = io.StringIO(newline="")
    writer = csv.writer(source_buffer)
    writer.writerow(headers)
    for index in range(10_000):
        writer.writerow([str(index), *(f"v{column}" for column in range(1, 51))])
    files = {identifier: source_buffer.getvalue().encode("utf-8")}
    output = {}
    context = fixture_context(files, output, studio_max_columns=64)
    source = StudioSource(file_id=identifier, format="csv")

    metadata = profile(source, context)
    first = run_studio(
        StudioRun(source=source, output="csv", filename="large-first.csv"), context
    )
    second = run_studio(
        StudioRun(source=source, output="csv", filename="large-second.csv"), context
    )

    rows = list(csv.reader(io.StringIO(output["large-first.csv"].decode())))
    assert len(metadata["columns"]) == 51
    assert metadata["max_columns"] == 64
    assert metadata["total"] == first.input_count == first.output_count == 10_000
    assert second.input_count == second.output_count == 10_000
    assert rows[0] == headers
    assert rows[1][0] == "0" and rows[-1][0] == "9999"
    assert output["large-first.csv"] == output["large-second.csv"]


def test_studio_resource_limits_are_configurable_and_actionable():
    narrow_id, record_id, export_id = uuid4(), uuid4(), uuid4()
    narrow_headers = ",".join(f"column_{index}" for index in range(52))
    with pytest.raises(NodeError, match="Use between 1 and 51 columns"):
        profile(
            StudioSource(file_id=narrow_id, format="csv"),
            fixture_context(
                {narrow_id: (narrow_headers + "\n").encode()},
                {},
                studio_max_columns=51,
            ),
        )

    record = "x" * (70 * 1024)
    with pytest.raises(NodeError, match="configured 64 KiB limit"):
        run_studio(
            StudioRun(
                source=StudioSource(file_id=record_id, format="csv"),
                output="csv",
                filename="record.csv",
            ),
            fixture_context(
                {record_id: f"value\n{record}\n".encode()},
                {},
                studio_record_bytes=64 * 1024,
            ),
        )

    with pytest.raises(NodeError, match="configured 1 KiB limit"):
        run_studio(
            StudioRun(
                source=StudioSource(file_id=export_id, format="csv"),
                output="csv",
                filename="export.csv",
            ),
            fixture_context(
                {export_id: b"value\n" + b"x" * 1500 + b"\n"},
                {},
                studio_export_bytes=1024,
            ),
        )


@pytest.mark.parametrize(
    ("content", "encoding", "expected_encoding", "expected_value"),
    [
        ("name\nZoë\n".encode(), None, "utf-8", "Zoë"),
        (
            codecs.BOM_UTF8 + "name\nZoë\n".encode(),
            None,
            "utf-8-sig",
            "Zoë",
        ),
        (
            codecs.BOM_UTF16_LE + "name\nZoë\n".encode("utf-16-le"),
            None,
            "utf-16",
            "Zoë",
        ),
        (
            codecs.BOM_UTF16_BE + "name\nZoë\n".encode("utf-16-be"),
            None,
            "utf-16",
            "Zoë",
        ),
        (
            codecs.BOM_UTF32_LE + "name\nZoë\n".encode("utf-32-le"),
            None,
            "utf-32",
            "Zoë",
        ),
        (
            codecs.BOM_UTF32_BE + "name\nZoë\n".encode("utf-32-be"),
            None,
            "utf-32",
            "Zoë",
        ),
        ("name\nJosé\n".encode("cp1252"), "cp1252", "cp1252", "José"),
    ],
)
def test_csv_supported_encodings_are_detected_or_explicit(
    content, encoding, expected_encoding, expected_value
):
    identifier = uuid4()
    source = StudioSource(file_id=identifier, format="csv", encoding=encoding)

    metadata = profile(source, fixture_context({identifier: content}, {}))

    assert metadata["encoding"] == expected_encoding
    assert metadata["rows"] == [[expected_value]]


@pytest.mark.parametrize(
    "content,reason",
    [
        (b"name\nBad\xff\n", "not valid UTF-8"),
        (b"name\nBad\x00\n", "NUL character"),
        ("name\nBad\x00\n".encode("utf-16"), "NUL character"),
    ],
)
def test_csv_rejects_malformed_encoding_and_nul_data(content, reason):
    identifier = uuid4()
    source = StudioSource(file_id=identifier, format="csv")

    with pytest.raises(NodeError, match=reason):
        profile(source, fixture_context({identifier: content}, {}))


def test_studio_dedup_preserves_ambiguous_composite_keys_and_respects_operation_order():
    identifier = uuid4()
    records = [
        {"key": None, "region": "north", "label": "none one"},
        {"key": None, "region": "north", "label": "none two"},
        {"key": "", "region": "north", "label": "empty one"},
        {"key": "", "region": "north", "label": "empty two"},
        {"key": "   ", "region": "north", "label": "spaces one"},
        {"key": "   ", "region": "north", "label": "spaces two"},
        {"key": "alpha", "region": None, "label": "missing one"},
        {"key": "alpha", "region": None, "label": "missing two"},
        {"key": 7, "region": "west", "label": "number"},
        {"key": "7", "region": "west", "label": "text"},
        {"key": "alpha", "region": "east", "label": "composite first"},
        {"key": "alpha", "region": "south", "label": "composite distinct"},
        {"key": "alpha", "region": "east", "label": "composite duplicate"},
    ]
    payload = json.dumps(records).encode()
    output = {}
    context = fixture_context({identifier: payload}, output)
    source = StudioSource(file_id=identifier, format="json")
    deduplicated = run_studio(
        StudioRun(
            source=source,
            operations=[{"operation": "deduplicate", "columns": ["key", "region"]}],
            output="json",
            filename="deduplicated.json",
        ),
        context,
    )

    assert (deduplicated.input_count, deduplicated.output_count) == (13, 12)
    assert [row["label"] for row in json.loads(output["deduplicated.json"])] == [
        row["label"] for row in records if row["label"] != "composite duplicate"
    ]

    ordered_id = uuid4()
    ordered_payload = json.dumps(
        [{"key": " Ada ", "id": 1}, {"key": "Ada", "id": 2}]
    ).encode()
    context = fixture_context({ordered_id: ordered_payload}, output)
    ordered_source = StudioSource(file_id=ordered_id, format="json")
    trim_then_dedup = run_studio(
        StudioRun(
            source=ordered_source,
            operations=[
                {"operation": "normalize", "column": "key", "normalization": "trim"},
                {"operation": "deduplicate", "columns": ["key"]},
            ],
            output="json",
            filename="trim-then-dedup.json",
        ),
        context,
    )
    dedup_then_trim = run_studio(
        StudioRun(
            source=ordered_source,
            operations=[
                {"operation": "deduplicate", "columns": ["key"]},
                {"operation": "normalize", "column": "key", "normalization": "trim"},
            ],
            output="json",
            filename="dedup-then-trim.json",
        ),
        context,
    )

    assert trim_then_dedup.output_count == 1
    assert dedup_then_trim.output_count == 2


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
        (
            b"status,region\na,b,extra\n",
            r"Record 1 contains 3 values; expected at most 2 columns",
        ),
        (b'status,region\n"unfinished,a\n', r"CSV record 2 is malformed"),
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
