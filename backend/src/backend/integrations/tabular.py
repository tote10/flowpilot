import base64
import binascii
import csv
import io
import math
from datetime import date, datetime, time, timedelta
from time import monotonic
from uuid import UUID
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import IllegalCharacterError, InvalidFileException
from pydantic import Field, RootModel, model_validator

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext, StoredArtifact
from backend.schemas.workflows import StrictModel

Cell = str | int | float | bool | None
MAX_ROWS = 1000
MAX_COLUMNS = 50
MAX_BYTES = 128 * 1024
MAX_BASE64 = 4 * ((MAX_BYTES + 2) // 3)
MAX_EXPANDED_EXCEL = 2 * 1024 * 1024


class ReadTable(StrictModel):
    content: str | None = Field(default=None, max_length=MAX_BASE64)
    file_id: UUID | None = None

    @model_validator(mode="after")
    def one_source(self) -> "ReadTable":
        if (self.content is None) == (self.file_id is None):
            raise ValueError("Provide exactly one of content or file_id")
        return self


def read_bytes(data: ReadTable, context: ConnectorContext) -> bytes:
    if data.content is not None:
        return decode(data.content)
    if data.file_id is None or context.read_file is None:
        raise NodeError("Workspace file access is unavailable")
    return context.read_file(data.file_id)


class WriteTable(StrictModel):
    rows: list[list[Cell]] = Field(max_length=MAX_ROWS)
    filename: str | None = Field(default=None, min_length=1, max_length=120)
    headers: list[Cell] | None = Field(
        default=None, min_length=1, max_length=MAX_COLUMNS
    )


class ReadWorkbook(ReadTable):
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


def validate_row(row: tuple | list, index: int, context: ConnectorContext) -> None:
    if index >= MAX_ROWS or len(row) > MAX_COLUMNS:
        raise NodeError("Table exceeds 1,000 rows or 50 columns")
    if monotonic() >= context.deadline:
        raise NodeError("Execution time limit exceeded")


def csv_read(data: ReadTable, context: ConnectorContext) -> Table:
    rows = []
    try:
        stream = io.StringIO(read_bytes(data, context).decode("utf-8-sig"), newline="")
        for index, row in enumerate(csv.reader(stream, strict=True)):
            validate_row(row, index, context)
            rows.append(row)
    except (UnicodeError, csv.Error):
        raise NodeError("File is not valid UTF-8 CSV") from None
    return Table(rows=rows)


def csv_write(data: WriteTable, context: ConnectorContext) -> FileOutput:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    for index, row in enumerate(output_rows(data)):
        validate_row(row, index, context)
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
    stream = io.BytesIO(read_bytes(data, context))
    try:
        with ZipFile(stream) as archive:
            contents = archive.infolist()
            if (
                len(contents) > 128
                or sum(item.file_size for item in contents) > MAX_EXPANDED_EXCEL
            ):
                raise NodeError("Expanded workbook exceeds its processing limit")
            for item in contents:
                if item.filename.endswith((".xml", ".rels")):
                    content = archive.read(item).replace(bytes(1), b"")
                    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
                        raise NodeError(
                            "Workbook XML document declarations are not allowed"
                        )
        workbook = load_workbook(
            stream, read_only=True, data_only=True, keep_links=False
        )
        try:
            if data.sheet is not None and data.sheet not in workbook.sheetnames:
                raise NodeError("Requested workbook sheet does not exist")
            sheet = (
                workbook.worksheets[0] if data.sheet is None else workbook[data.sheet]
            )
            sheet.reset_dimensions()
            result = []
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                validate_row(row, index, context)
                result.append([excel_value(value) for value in row])
            return Table(rows=result)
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


TABULAR = {
    "csv.read": Connector(ReadTable, Table, csv_read),
    "csv.write": Connector(WriteTable, FileOutput, csv_write),
    "excel.read": Connector(ReadWorkbook, Table, excel_read),
    "excel.write": Connector(WriteTable, FileOutput, excel_write),
}
