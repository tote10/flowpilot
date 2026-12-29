"""Shared parsing and profiling for Studio samples and worker runs."""

import codecs
import csv
import io
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from time import monotonic
from typing import BinaryIO, Literal
from uuid import UUID
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException
from pydantic import Field

from backend.engine.executor import NodeError
from backend.integrations.data_pipeline import blank, inferred
from backend.integrations.sdk import ConnectorContext
from backend.integrations.tabular import Cell, excel_value, open_workbook
from backend.schemas.workflows import StrictModel

Format = Literal["csv", "xlsx", "json"]
SAMPLE_SIZE = 500
MAX_RECORD_BYTES = 1024 * 1024
DEFAULT_MAX_COLUMNS = 256


class StudioSource(StrictModel):
    file_id: UUID
    format: Format
    header: bool = True
    sheet: str | None = Field(default=None, max_length=31)
    encoding: Literal["utf-8", "utf-8-sig", "utf-16", "utf-32", "cp1252"] | None = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    offset: int = Field(default=0, ge=0, le=9_007_199_254_740_991)
    limit: int | None = Field(default=None, ge=1, le=9_007_199_254_740_991)


def checkpoint(context: ConnectorContext) -> None:
    if monotonic() >= context.deadline:
        raise NodeError(
            "Dataset processing timed out. Review the steps or use an advanced range."
        )
    if context.cancelled and context.cancelled():
        raise NodeError("Dataset processing was cancelled")


def json_line(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def json_records(source: BinaryIO) -> Iterator[dict[str, Cell]]:
    """Decode one JSON record at a time and validate the entire array."""
    decoder = json.JSONDecoder(object_pairs_hook=unique_object)
    wrapper = io.TextIOWrapper(source, encoding="utf-8-sig")
    buffer = ""

    def refill() -> bool:
        nonlocal buffer
        if len(buffer) > MAX_RECORD_BYTES:
            raise NodeError("A JSON record exceeds the 1 MiB processing limit")
        chunk = wrapper.read(65536)
        buffer += chunk
        return bool(chunk)

    def first() -> str:
        nonlocal buffer
        buffer = buffer.lstrip(" \r\n\t")
        while not buffer and refill():
            buffer = buffer.lstrip(" \r\n\t")
        return buffer[:1]

    try:
        if first() != "[":
            raise NodeError("Choose a JSON array of flat records")
        buffer = buffer[1:]
        if first() != "]":
            while True:
                first()
                while True:
                    try:
                        value, end = decoder.raw_decode(buffer)
                        break
                    except ValueError:
                        if not refill():
                            raise NodeError(
                                "JSON contains an invalid or incomplete record"
                            ) from None
                if not isinstance(value, dict) or any(
                    isinstance(cell, (dict, list)) for cell in value.values()
                ):
                    raise NodeError("JSON records must be flat objects")
                yield value
                buffer = buffer[end:]
                if first() == "]":
                    break
                if first() != ",":
                    raise NodeError("JSON records must be separated by commas")
                buffer = buffer[1:]
        buffer = buffer[1:]
        if first():
            raise NodeError("Unexpected data after the JSON array")
    finally:
        wrapper.detach()


def unique_object(pairs: list[tuple[str, Cell]]) -> dict[str, Cell]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise NodeError("JSON records contain duplicate column names")
    return result


def csv_rows(rows: Iterator[list[str]]) -> Iterator[list[str]]:
    iterator = iter(rows)
    number = 0
    while True:
        try:
            row = next(iterator)
        except StopIteration:
            return
        except csv.Error as error:
            raise NodeError(
                f"CSV record {number + 1} is malformed: {error}. Check its quoting and delimiters."
            ) from error
        number += 1
        if any("\x00" in value for value in row):
            raise NodeError(
                f"CSV record {number} contains a NUL character; check the selected encoding."
            )
        yield row


def csv_encoding(stream: BinaryIO, context: ConnectorContext) -> str:
    head = stream.read(4)
    stream.seek(0)
    if head.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return "utf-32"
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    try:
        for chunk in iter(lambda: stream.read(65536), b""):
            checkpoint(context)
            decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeError as error:
        raise NodeError(
            "CSV is not valid UTF-8. Select its encoding in CSV import settings."
        ) from error
    finally:
        stream.seek(0)
    return "utf-8-sig" if head.startswith(codecs.BOM_UTF8) else "utf-8"


def header_names(raw: list[Cell], max_columns: int = DEFAULT_MAX_COLUMNS) -> list[str]:
    if not raw or len(raw) > max_columns:
        raise NodeError(f"Use between 1 and {max_columns} columns")
    if any(
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 120
        or any(not char.isprintable() for char in name)
        for name in raw
    ):
        raise NodeError(
            "Column headings must be printable text, 1–120 characters. Correct the headings or turn off the header setting."
        )
    if len(set(raw)) != len(raw):
        raise NodeError(
            "Column headings are duplicated. Make each heading unique or turn off the header setting."
        )
    return [str(name) for name in raw]


@contextmanager
def dataset(
    config: StudioSource, context: ConnectorContext
) -> Iterator[tuple[list[str], Iterator[list[Cell]], dict]]:
    if not context.open_file:
        raise NodeError("Workspace files are unavailable")
    with context.open_file(config.file_id) as stream:
        try:
            if config.format == "csv":
                encoding = config.encoding or csv_encoding(stream, context)
                text = io.TextIOWrapper(stream, encoding=encoding, newline="")
                try:
                    sample = text.read(16384)
                    text.seek(0)
                    delimiter = config.delimiter
                    if delimiter is None:
                        try:
                            delimiter = (
                                csv.Sniffer()
                                .sniff(sample, delimiters=",;\t|")
                                .delimiter
                            )
                        except csv.Error:
                            first_line = sample.splitlines()[0] if sample else ""
                            delimiter = max(
                                ",;\t|",
                                key=lambda choice: len(
                                    next(csv.reader([first_line], delimiter=choice))
                                ),
                            )
                    rows = iter(
                        csv_rows(csv.reader(text, delimiter=delimiter, strict=True))
                    )
                    yield rows_with_header(
                        rows,
                        config.header,
                        {"encoding": encoding, "delimiter": delimiter},
                        context.studio_max_columns,
                    )
                finally:
                    text.detach()
            elif config.format == "xlsx":
                book = open_workbook(stream, context)
                try:
                    if config.sheet and config.sheet not in book.sheetnames:
                        raise NodeError("The selected worksheet is missing")
                    sheet = book[config.sheet] if config.sheet else book.worksheets[0]
                    sheet.reset_dimensions()
                    rows = (
                        [excel_value(value) for value in row]
                        for row in sheet.iter_rows(values_only=True)
                    )
                    header, records, info = rows_with_header(
                        rows,
                        config.header,
                        {"sheets": book.sheetnames},
                        context.studio_max_columns,
                    )
                    yield (
                        header,
                        (
                            row + [None] * max(0, len(header) - len(row))
                            for row in records
                        ),
                        info,
                    )
                finally:
                    book.close()
            else:
                names: dict[str, None] = {}
                for number, record in enumerate(json_records(stream)):
                    if number % 512 == 0:
                        checkpoint(context)
                    names.update(dict.fromkeys(record))
                    if len(names) > context.studio_max_columns:
                        raise NodeError(
                            f"JSON contains more than {context.studio_max_columns} columns"
                        )
                header = header_names(list(names), context.studio_max_columns)
                stream.seek(0)
                yield (
                    header,
                    (
                        [row.get(name) for name in header]
                        for row in json_records(stream)
                    ),
                    {"encoding": "utf-8"},
                )
        except (
            UnicodeError,
            csv.Error,
            InvalidFileException,
            BadZipFile,
            ValueError,
            RecursionError,
            KeyError,
        ) as error:
            raise NodeError(
                "The dataset could not be read. Check its encoding, delimiters, or workbook structure."
            ) from error


def rows_with_header(
    rows: Iterator[list[Cell]],
    header: bool,
    info: dict,
    max_columns: int = DEFAULT_MAX_COLUMNS,
) -> tuple[list[str], Iterator[list[Cell]], dict]:
    first = next(rows, None)
    if not first:
        raise NodeError("The selected dataset has no headings or records")
    if header:
        return header_names(first, max_columns), rows, info

    def all_rows() -> Iterator[list[Cell]]:
        yield first
        yield from rows

    return (
        header_names(
            [f"Column {number}" for number in range(1, len(first) + 1)], max_columns
        ),
        all_rows(),
        info,
    )


def checked_rows(
    header: list[str], rows: Iterator[list[Cell]], context: ConnectorContext
) -> Iterator[list[Cell]]:
    number = 0
    for row in rows:
        if not row:
            continue
        number += 1
        if number % 512 == 1:
            checkpoint(context)
        if len(row) > len(header):
            raise NodeError(
                f"Record {number} contains {len(row)} values; expected at most {len(header)} columns."
            )
        yield row + [None] * (len(header) - len(row))


def value_type(value: Cell) -> str:
    if blank(value):
        return "empty"
    if isinstance(value, str):
        if re.fullmatch(r"[+-]?0\d+", value):
            return "identifier"
        if re.fullmatch(r"[+-]?(?:[$€£¥]|[A-Z]{3}\s)\s*\d[\d,.]*", value):
            return "currency"
        if re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?\s*%", value):
            return "percentage"
        if "T" in value or " " in value:
            try:
                datetime.fromisoformat(value)
                return "timestamp"
            except ValueError:
                pass
    return inferred([value])


def profile(config: StudioSource, context: ConnectorContext) -> dict:
    with dataset(config, context) as (header, rows, info):
        missing = [0] * len(header)
        samples: list[list[Cell]] = []
        sample_bytes = 0
        total = 0
        for total, row in enumerate(checked_rows(header, rows, context), 1):
            for index, value in enumerate(row):
                missing[index] += blank(value)
            if total <= SAMPLE_SIZE and sample_bytes <= 512 * 1024:
                samples.append(row)
                sample_bytes += len(json_line(row))
        result = []
        for index, name in enumerate(header):
            values = [row[index] for row in samples if not blank(row[index])]
            distinct = list({json_line(value): value for value in values}.values())
            kinds = {value_type(value) for value in values}
            kind = (
                next(iter(kinds))
                if len(kinds) == 1
                else "empty"
                if not kinds
                else "mixed"
            )
            if kinds == {"integer", "number"}:
                kind = "number"
            result.append(
                {
                    "name": name,
                    "type": kind,
                    "missing": missing[index],
                    "suggestions": [
                        value
                        for value in distinct
                        if not isinstance(value, str) or len(value) <= 120
                    ][:20],
                    "suggestions_incomplete": len(samples) < total
                    or len(distinct) > 20
                    or any(
                        isinstance(value, str) and len(value) > 120
                        for value in distinct
                    ),
                    "sample_distinct": len(distinct),
                    "format_warning": any(
                        isinstance(value, str) and value.strip() != value
                        for value in values
                    ),
                }
            )
        return {
            **info,
            "sheets": info.get("sheets", []),
            "max_columns": context.studio_max_columns,
            "columns": result,
            "total": total,
            "sample_count": len(samples),
            "sample_duplicates": len(samples)
            - len({json_line(row) for row in samples}),
            "rows": display_rows(samples),
        }


def display_rows(rows: list[list[Cell]]) -> list[list[Cell]]:
    return [
        [
            value[:240] + "…" if isinstance(value, str) and len(value) > 240 else value
            for value in row
        ]
        for row in rows[:10]
    ]
