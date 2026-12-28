import base64
import binascii
import csv
import io
import json
import math
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from time import monotonic
from typing import BinaryIO
from uuid import UUID
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import IllegalCharacterError, InvalidFileException
from pydantic import Field, RootModel, model_validator

from backend.engine.executor import NodeError
from backend.engine.json_data import json_size
from backend.integrations.sdk import Connector, ConnectorContext, StoredArtifact
from backend.schemas.workflows import StrictModel

Cell = str | int | float | bool | None
MAX_ROWS = 1000
MAX_COLUMNS = 50
MAX_READ_ROWS = 100_000
MAX_READ_COLUMNS = 256
MAX_BYTES = 128 * 1024
MAX_BASE64 = 4 * ((MAX_BYTES + 2) // 3)
MAX_EXPANDED_EXCEL = 24 * 1024 * 1024


class ReadTable(StrictModel):
    content: str | None = Field(default=None, max_length=MAX_BASE64)
    file_id: UUID | None = None

    @model_validator(mode="after")
    def one_source(self) -> "ReadTable":
        if (self.content is None) == (self.file_id is None):
            raise ValueError("Provide exactly one of content or file_id")
        return self


@contextmanager
def open_bytes(data: ReadTable, context: ConnectorContext) -> Iterator[BinaryIO]:
    if data.file_id is not None and context.open_file is not None:
        with context.open_file(data.file_id) as stream:
            yield stream
        return
    if data.content is not None:
        value = decode(data.content)
    elif data.file_id is not None and context.read_file is not None:
        value = context.read_file(data.file_id)
    else:
        raise NodeError("Workspace file access is unavailable")
    with io.BytesIO(value) as stream:
        yield stream


def read_bytes(data: ReadTable, context: ConnectorContext) -> bytes:
    # MIME parsing and the existing OCR protocol intentionally retain the small input budget.
    with open_bytes(data, context) as stream:
        value = stream.read(MAX_BYTES + 1)
    if len(value) > MAX_BYTES:
        raise NodeError("This connector accepts files up to 128 KiB")
    return value


class ReadRows(ReadTable):
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int | None = Field(default=None, ge=1, le=MAX_READ_ROWS)
    header: bool = False


class WriteTable(StrictModel):
    rows: list[list[Cell]] = Field(max_length=MAX_READ_ROWS)
    filename: str | None = Field(default=None, min_length=1, max_length=120)
    headers: list[Cell] | None = Field(
        default=None, min_length=1, max_length=MAX_READ_COLUMNS
    )


class ReadWorkbook(ReadRows):
    sheet: str | None = Field(default=None, min_length=1, max_length=31)


class Table(StrictModel):
    rows: list[list[Cell]]


class Artifact(StrictModel):
    media_type: str
    content: str


class FileOutput(RootModel[Artifact | StoredArtifact]):
    pass


def write_artifact(
    value: bytes,
    media_type: str,
    extension: str,
    filename: str | None,
    context: ConnectorContext,
) -> FileOutput:
    if filename is None:
        return FileOutput(artifact(value, media_type))
    if not filename.lower().endswith(extension):
        raise NodeError(f"Output filename must end in {extension}")
    if context.save_file is None:
        raise NodeError("Workspace file storage is unavailable")
    return FileOutput(context.save_file(filename, value))


def decode(data: str) -> bytes:
    try:
        value = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        raise NodeError("File content must be valid base64") from None
    if len(value) > MAX_BYTES:
        raise NodeError("File exceeds 128 KiB")
    return value


def artifact(value: bytes, media_type: str) -> Artifact:
    if len(value) > MAX_BYTES:
        raise NodeError("File exceeds 128 KiB")
    return Artifact(content=base64.b64encode(value).decode(), media_type=media_type)


def validate_row(
    row: tuple | list,
    index: int,
    context: ConnectorContext,
    *,
    max_rows: int = MAX_ROWS,
    max_columns: int = MAX_COLUMNS,
) -> None:
    if index >= max_rows:
        raise NodeError(f"Table row limit exceeded ({max_rows:,} rows).")
    if len(row) > max_columns:
        raise NodeError(f"Table column limit exceeded ({max_columns:,} columns).")
    if monotonic() >= context.deadline:
        raise NodeError("Execution time limit exceeded")


def read_window(
    source: Iterator[list[Cell]],
    data: ReadRows,
    context: ConnectorContext,
) -> Table:
    rows: list[list[Cell]] = []
    remaining = 240 * 1024
    for index, row in enumerate(source):
        if monotonic() >= context.deadline:
            raise NodeError("Execution time limit exceeded")
        data_index = index - int(data.header)
        if 0 <= data_index < data.offset:
            continue
        if data.limit is not None and data_index >= data.offset + data.limit:
            break
        validate_row(
            row,
            len(rows) - int(data.header and bool(rows)),
            context,
            max_rows=MAX_READ_ROWS,
            max_columns=MAX_READ_COLUMNS,
        )
        try:
            remaining -= json_size(row) + 1
        except ValueError:
            remaining = -1
        if remaining < 0:
            raise NodeError("Table output is too large. Read a smaller row window.")
        rows.append(row)
    return Table(rows=rows)


def csv_read(data: ReadRows, context: ConnectorContext) -> Table:
    try:
        with open_bytes(data, context) as source:
            stream = io.TextIOWrapper(source, encoding="utf-8-sig", newline="")
            try:
                return read_window(csv.reader(stream, strict=True), data, context)
            finally:
                stream.detach()
    except (UnicodeError, csv.Error):
        raise NodeError("File is not valid UTF-8 CSV") from None


def csv_write(data: WriteTable, context: ConnectorContext) -> FileOutput:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    for index, row in enumerate(output_rows(data)):
        validate_row(
            row, index, context, max_rows=MAX_READ_ROWS, max_columns=MAX_READ_COLUMNS
        )
        writer.writerow([escape_formula(cell) for cell in row])
        if stream.tell() > MAX_BYTES:
            raise NodeError("File exceeds 128 KiB")
    return write_artifact(
        stream.getvalue().encode(), "text/csv", ".csv", data.filename, context
    )


def output_rows(data: WriteTable) -> list[list[Cell]]:
    if data.headers is None:
        return data.rows
    if any(len(row) != len(data.headers) for row in data.rows):
        raise NodeError("Table rows must match the header width")
    return [data.headers, *data.rows]


def escape_formula(value: Cell) -> Cell:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def excel_read(data: ReadWorkbook, context: ConnectorContext) -> Table:
    try:
        with open_bytes(data, context) as stream:
            return read_excel_stream(stream, data, context)
    except (
        BadZipFile,
        InvalidFileException,
        KeyError,
        IndexError,
        ValueError,
        ParseError,
    ):
        raise NodeError("File is not a supported XLSX workbook") from None


def open_workbook(stream: BinaryIO, context: ConnectorContext) -> Workbook:
    with ZipFile(stream) as archive:
        contents = archive.infolist()
        if (
            len(contents) > 128
            or sum(item.file_size for item in contents) > MAX_EXPANDED_EXCEL
        ):
            raise NodeError("Expanded workbook exceeds its 24 MiB processing limit")
        for item in contents:
            if item.filename.endswith((".xml", ".rels")):
                with archive.open(item) as xml:
                    tail = b""
                    for chunk in iter(lambda: xml.read(64 * 1024), b""):
                        if monotonic() >= context.deadline:
                            raise NodeError("Execution time limit exceeded")
                        section = tail + chunk.replace(b"\0", b"")
                        if b"<!DOCTYPE" in section or b"<!ENTITY" in section:
                            raise NodeError(
                                "Workbook XML document declarations are not allowed"
                            )
                        tail = section[-10:]
    return load_workbook(stream, read_only=True, data_only=True, keep_links=False)


def read_excel_stream(
    stream: BinaryIO, data: ReadWorkbook, context: ConnectorContext
) -> Table:
    workbook = open_workbook(stream, context)
    try:
        if data.sheet is not None and data.sheet not in workbook.sheetnames:
            raise NodeError("Requested workbook sheet does not exist")
        sheet = workbook.worksheets[0] if data.sheet is None else workbook[data.sheet]
        sheet.reset_dimensions()
        return read_window(
            (
                [excel_value(value) for value in row]
                for row in sheet.iter_rows(values_only=True)
            ),
            data,
            context,
        )
    finally:
        workbook.close()


def excel_value(value: object) -> Cell:
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise NodeError("Workbook contains an unsupported cell type")


def excel_write(data: WriteTable, context: ConnectorContext) -> FileOutput:
    stream = io.BytesIO()
    workbook = Workbook()
    try:
        for index, row in enumerate(output_rows(data)):
            validate_row(row, index, context)
            workbook.active.append([escape_formula(cell) for cell in row])
        workbook.save(stream)
    except (ValueError, IllegalCharacterError):
        raise NodeError("Workbook contains an invalid cell value") from None
    finally:
        workbook.close()
    return write_artifact(
        stream.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
        data.filename,
        context,
    )


class Sheets(StrictModel):
    sheets: list[str]


def excel_sheets(data: ReadTable, context: ConnectorContext) -> Sheets:
    try:
        with open_bytes(data, context) as stream:
            workbook = open_workbook(stream, context)
            try:
                return Sheets(sheets=workbook.sheetnames)
            finally:
                workbook.close()
    except (
        BadZipFile,
        InvalidFileException,
        KeyError,
        IndexError,
        ValueError,
        ParseError,
    ):
        raise NodeError("File is not a supported XLSX workbook") from None


def json_read(data: ReadRows, context: ConnectorContext) -> Table:
    try:
        with open_bytes(data, context) as stream:
            raw = stream.read(240 * 1024 + 1)
        if len(raw) > 240 * 1024:
            raise NodeError("JSON inputs must be at most 240 KiB")
        records = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(records, list):
            raise ValueError
        if len(records) > MAX_READ_ROWS:
            raise NodeError(f"JSON row limit exceeded ({MAX_READ_ROWS:,} rows).")
        columns: dict[str, None] = {}
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                raise TypeError
            validate_row(
                list(record),
                index,
                context,
                max_rows=MAX_READ_ROWS,
                max_columns=MAX_READ_COLUMNS,
            )
            if any(
                value is not None and type(value) not in {str, int, float, bool}
                for value in record.values()
            ):
                raise ValueError
            columns.update(dict.fromkeys(record))
            if len(columns) > MAX_READ_COLUMNS:
                raise NodeError(
                    f"JSON column limit exceeded ({MAX_READ_COLUMNS:,} columns)."
                )
        window = records[
            data.offset : None if data.limit is None else data.offset + data.limit
        ]
        rows = [[record.get(name) for name in columns] for record in window]
        result = Table(rows=[list(columns), *rows] if columns else [])
        if json_size(result.rows) > 224 * 1024:
            raise ValueError
        return result
    except (ValueError, TypeError, RecursionError):
        raise NodeError(
            "Use a UTF-8 JSON array of flat records within the row, column and value limits"
        ) from None


def json_write(data: WriteTable, context: ConnectorContext) -> FileOutput:
    if data.headers is None:
        if not data.rows:
            raise NodeError("JSON export requires text column names")
        columns, *rows = data.rows
    else:
        columns, rows = data.headers, data.rows
    if (
        not columns
        or any(not isinstance(name, str) or not name.strip() for name in columns)
        or len(set(columns)) != len(columns)
    ):
        raise NodeError("JSON export requires unique, nonempty text column names")
    try:
        records = []
        for index, row in enumerate(rows):
            validate_row(row, index, context)
            records.append(dict(zip(columns, row, strict=True)))
        json_size(records)
        encoded = json.dumps(
            records, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    except ValueError:
        raise NodeError(
            "JSON export rows must match the headers and stay within the output limit"
        ) from None
    return write_artifact(encoded, "application/json", ".json", data.filename, context)


TABULAR = {
    "csv.read": Connector(ReadRows, Table, csv_read),
    "csv.write": Connector(WriteTable, FileOutput, csv_write),
    "excel.sheets": Connector(ReadTable, Sheets, excel_sheets),
    "json.read": Connector(ReadRows, Table, json_read),
    "json.write": Connector(WriteTable, FileOutput, json_write),
    "excel.read": Connector(ReadWorkbook, Table, excel_read),
    "excel.write": Connector(WriteTable, FileOutput, excel_write),
}
