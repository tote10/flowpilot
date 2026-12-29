"""File-backed Studio workflows. Only metadata crosses workflow node boundaries."""

import csv
import io
import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from decimal import Decimal
from itertools import groupby, islice
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Literal

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from pydantic import Field

from backend.engine.executor import NodeError
from backend.integrations.data_pipeline import (
    ColumnOperation,
    CombineOptions,
    FilterOperation,
    GroupOperation,
    Operation,
    SortOperation,
    apply_operation,
    blank,
    dedup_key,
    header_index,
    predicate,
    typed,
)
from backend.integrations.sdk import Connector, ConnectorContext, StoredArtifact
from backend.integrations.studio_source import (
    SAMPLE_SIZE,
    Format,
    StudioSource,
    checked_rows,
    checkpoint,
    dataset,
    display_rows,
    header_names,
    json_line,
    value_type,
)
from backend.integrations.tabular import Cell, escape_formula
from backend.schemas.workflows import StrictModel

SQLITE_PAGE_BYTES = 4096


class StudioPlan(StrictModel):
    source: StudioSource
    second: StudioSource | None = None
    combine: CombineOptions | None = None
    operations: list[Operation] = Field(default_factory=list, max_length=24)
    trim_text: bool = False


class StudioRun(StudioPlan):
    output: Format
    filename: str = Field(min_length=1, max_length=120)


class StudioResult(StoredArtifact):
    input_count: int
    second_count: int | None = None
    output_count: int


def report(
    context: ConnectorContext, phase: str, count: int, total: int | None = None
) -> None:
    checkpoint(context)
    if context.progress:
        context.progress(phase, count, total)


def stored_rows(
    db: sqlite3.Connection, table: Literal["current", "secondary"]
) -> Iterator[list[Cell]]:
    for (payload,) in db.execute(f"SELECT payload FROM {table} ORDER BY rowid"):
        yield json.loads(payload)


def write_rows(
    db: sqlite3.Connection,
    table: Literal["current", "secondary", "next_stage"],
    rows: Iterator[list[Cell]],
    context: ConnectorContext,
    phase: str,
    total: int | None = None,
) -> int:
    count = 0

    def payloads() -> Iterator[tuple[str]]:
        nonlocal count
        for count, row in enumerate(rows, 1):
            if count % 512 == 1:
                report(context, phase, count - 1, total)
            payload = json_line(row)
            if len(payload.encode("utf-8")) > context.studio_record_bytes:
                raise NodeError(
                    f"A processed record exceeds the configured {context.studio_record_bytes // 1024} KiB limit. Select fewer columns or reduce field lengths."
                )
            yield (payload,)

    db.execute(f"CREATE TABLE {table} (payload TEXT NOT NULL)")
    db.executemany(f"INSERT INTO {table} VALUES (?)", payloads())
    report(context, phase, count, total)
    return count


def read_source(
    db: sqlite3.Connection,
    table: Literal["current", "secondary"],
    config: StudioSource,
    context: ConnectorContext,
    preview: bool,
    trim_text: bool = False,
) -> tuple[list[str], int]:
    with dataset(config, context) as (header, rows, _):
        records = checked_rows(header, rows, context)
        if trim_text:
            records = (
                [value.strip() if isinstance(value, str) else value for value in row]
                for row in records
            )
        limit = (
            min(config.limit or SAMPLE_SIZE, SAMPLE_SIZE) if preview else config.limit
        )
        stop = None if limit is None else config.offset + limit
        return header, write_rows(
            db,
            table,
            islice(records, config.offset, stop),
            context,
            "Reading " + ("input" if table == "current" else "second input"),
        )


def key_function(indices: list[int]) -> Callable[[str], str | None]:
    def make_key(payload: str) -> str | None:
        row = json.loads(payload)
        key = dedup_key(row[index] for index in indices)
        return None if key is None else json_line(key)

    return make_key


def combine_sources(
    db: sqlite3.Connection,
    left: list[str],
    right: list[str],
    options: CombineOptions,
    context: ConnectorContext,
) -> tuple[list[str], Iterator[list[Cell]]]:
    if options.mode == "append":
        if left != right:
            raise NodeError(
                "Append requires matching column headings in the same order"
            )

        def appended() -> Iterator[list[Cell]]:
            yield from stored_rows(db, "current")
            yield from stored_rows(db, "secondary")

        return left, appended()
    if not options.left_key or not options.right_key:
        raise NodeError("Choose a key column from each dataset")
    li = header_index(left, options.left_key)
    ri = header_index(right, options.right_key)
    indices = [index for index in range(len(right)) if index != ri]
    columns = header_names(
        [
            *left,
            *(
                right[index] + " (right)" if right[index] in left else right[index]
                for index in indices
            ),
        ],
        context.studio_max_columns,
    )
    make_key = key_function([ri])
    left_key = key_function([li])
    db.create_function(
        "right_key",
        1,
        lambda value: None if blank(json.loads(value)[ri]) else make_key(value),
        deterministic=True,
    )
    db.execute("CREATE INDEX secondary_key ON secondary (right_key(payload))")

    def joined() -> Iterator[list[Cell]]:
        for index, (left_payload,) in enumerate(
            db.execute("SELECT payload FROM current ORDER BY rowid")
        ):
            if index % 512 == 0:
                checkpoint(context)
            left_row = json.loads(left_payload)
            matches = db.execute(
                "SELECT payload FROM secondary WHERE right_key(payload) = ? ORDER BY rowid",
                (left_key(left_payload),),
            )
            matched = False
            for (right_payload,) in matches:
                matched = True
                right_row = json.loads(right_payload)
                yield [*left_row, *(right_row[index] for index in indices)]
            if not matched and options.mode == "left":
                yield [*left_row, *([None] * len(indices))]

    return columns, joined()


def grouped(
    db: sqlite3.Connection,
    header: list[str],
    operation: GroupOperation,
    context: ConnectorContext,
) -> tuple[list[str], Iterator[list[Cell]]]:
    keys = [header_index(header, name) for name in operation.group_by]
    columns = [
        header_index(header, item.column) if item.column is not None else None
        for item in operation.measures
    ]
    if any(
        column is None and item.operation != "count"
        for column, item in zip(columns, operation.measures, strict=True)
    ):
        raise NodeError("Choose a column for each numeric summary")
    names = header_names(
        [*operation.group_by, *(measure.name for measure in operation.measures)],
        context.studio_max_columns,
    )
    db.create_function("group_key", 1, key_function(keys), deterministic=True)

    def rows() -> Iterator[list[Cell]]:
        cursor = db.execute(
            "SELECT group_key(payload), payload FROM current ORDER BY 1, rowid"
        )
        groups = groupby(cursor, key=lambda pair: pair[0]) if keys else [("[]", cursor)]
        processed = 0
        for key, records in groups:
            counts = [0] * len(columns)
            totals: list[Decimal | None] = [None] * len(columns)
            for _, payload in records:
                if processed % 512 == 0:
                    report(context, "Grouping records", processed)
                processed += 1
                row = json.loads(payload)
                for index, (column, measure) in enumerate(
                    zip(columns, operation.measures, strict=True)
                ):
                    value = 1 if column is None else row[column]
                    if blank(value):
                        continue
                    counts[index] += 1
                    if measure.operation == "count":
                        continue
                    if isinstance(value, bool):
                        raise TypeError
                    numeric = Decimal(str(value))
                    if not numeric.is_finite():
                        raise ValueError
                    previous = totals[index]
                    if previous is None:
                        totals[index] = numeric
                    elif measure.operation == "min":
                        totals[index] = min(previous, numeric)
                    elif measure.operation == "max":
                        totals[index] = max(previous, numeric)
                    else:
                        totals[index] = previous + numeric
            output = [value for _, value in json.loads(key)]
            for index, measure in enumerate(operation.measures):
                total = totals[index]
                if measure.operation == "count":
                    output.append(counts[index])
                    continue
                if total is None:
                    output.append(0 if measure.operation == "sum" else None)
                    continue
                if measure.operation == "average":
                    total /= counts[index]
                number = float(total)
                if not isfinite(number):
                    raise NodeError("Numeric summary exceeds the supported range")
                output.append(
                    int(total) if total == total.to_integral_value() else number
                )
            yield output

    return names, rows()


def operation_rows(
    db: sqlite3.Connection,
    header: list[str],
    operation: Operation,
    context: ConnectorContext,
) -> tuple[list[str], Iterator[list[Cell]]]:
    def scanned_rows() -> Iterator[list[Cell]]:
        for number, row in enumerate(stored_rows(db, "current")):
            if number % 512 == 0:
                checkpoint(context)
            yield row

    rows = scanned_rows()
    if isinstance(operation, GroupOperation):
        return grouped(db, header, operation, context)
    if isinstance(operation, FilterOperation):
        check = predicate(operation.condition, header)
        return header, (row for row in rows if check(row))
    if isinstance(operation, ColumnOperation) and operation.operation == "deduplicate":
        indices = [header_index(header, name) for name in operation.columns]
        db.create_function("row_key", 1, key_function(indices), deterministic=True)
        retained_row = "min" if operation.keep == "first" else "max"
        query = f"""
            SELECT payload FROM current
            WHERE row_key(payload) IS NULL
               OR rowid IN (
                    SELECT {retained_row}(rowid) FROM current
                    WHERE row_key(payload) IS NOT NULL
                    GROUP BY row_key(payload)
               )
            ORDER BY rowid
        """
        return header, (json.loads(payload) for (payload,) in db.execute(query))
    if isinstance(operation, SortOperation):
        index = header_index(header, operation.column)

        def sort_key(payload: str) -> str | None:
            cell = json.loads(payload)[index]
            return None if blank(cell) else json_line(typed(cell, operation.type))

        def compare(left: str, right: str) -> int:
            a, b = json.loads(left), json.loads(right)
            if isinstance(a, str) != isinstance(b, str):
                return 1 if isinstance(a, str) else -1
            return (a > b) - (a < b)

        db.create_function("sort_key", 1, sort_key, deterministic=True)
        db.create_collation("studio_order", compare)
        direction = "DESC" if operation.descending else "ASC"
        query = f"SELECT payload FROM current ORDER BY sort_key(payload) IS NULL, sort_key(payload) COLLATE studio_order {direction}, rowid"
        return header, (json.loads(payload) for (payload,) in db.execute(query))
    names, _ = apply_operation(header, [], operation, context)

    def transformed():
        for number, row in enumerate(rows, 1):
            if number % 512 == 1:
                checkpoint(context)
            try:
                yield from apply_operation(header, [row], operation, context)[1]
            except NodeError as error:
                raise NodeError(f"Record {number}: {error}") from None

    return header_names(names, context.studio_max_columns), transformed()


def promote(db: sqlite3.Connection) -> None:
    db.execute("DROP TABLE current")
    db.execute("ALTER TABLE next_stage RENAME TO current")
    db.commit()


def process(
    db: sqlite3.Connection,
    config: StudioPlan,
    context: ConnectorContext,
    preview: bool = False,
) -> tuple[list[str], int, int | None, int, list[list[str]]]:
    header, count = read_source(
        db, "current", config.source, context, preview, config.trim_text
    )
    input_count = count
    second_count = None
    if config.second:
        if config.combine is None:
            raise NodeError("Choose how to combine the datasets")
        right, second_count = read_source(
            db, "secondary", config.second, context, preview, config.trim_text
        )
        header, rows = combine_sources(db, header, right, config.combine, context)
        count = write_rows(db, "next_stage", rows, context, "Combining datasets")
        promote(db)
        db.execute("DROP TABLE secondary")
    schemas = [header]
    for number, operation in enumerate(config.operations, 1):
        try:
            report(context, f"Step {number}: {operation.operation}", 0, count)
            header, rows = operation_rows(db, header, operation, context)
            count = write_rows(
                db,
                "next_stage",
                rows,
                context,
                f"Step {number}: {operation.operation}",
                count,
            )
            promote(db)
        except (
            NodeError,
            ValueError,
            ArithmeticError,
            TypeError,
            sqlite3.OperationalError,
        ) as error:
            message = (
                str(error)
                if isinstance(error, NodeError)
                else "Check the selected columns and value types."
            )
            raise NodeError(
                f"Step {number} ({operation.operation}): {message}"
            ) from None
        schemas.append(header)
    return header, input_count, second_count, count, schemas


def connection(directory: str, context: ConnectorContext) -> sqlite3.Connection:
    db = sqlite3.connect(Path(directory) / "dataset.db")
    db.execute(
        "PRAGMA journal_mode=OFF"
    )  # Scratch database is discarded on any failure.
    db.execute("PRAGMA temp_store=FILE")
    db.execute("PRAGMA cache_size=-8192")
    pages = max(1, context.studio_scratch_bytes // SQLITE_PAGE_BYTES)
    db.execute(f"PRAGMA max_page_count={pages}")

    def interrupted() -> int:
        try:
            checkpoint(context)
        except NodeError:
            return 1
        return 0

    db.set_progress_handler(interrupted, 65536)
    return db


def preview_plan(config: StudioPlan, context: ConnectorContext) -> dict:
    with (
        TemporaryDirectory() as directory,
        closing(connection(directory, context)) as db,
    ):
        header, inputs, _, count, schemas = process(db, config, context, preview=True)
        rows = list(islice(stored_rows(db, "current"), 10))
        return {
            "columns": [
                {
                    "name": name,
                    "type": value_type(
                        next((row[i] for row in rows if not blank(row[i])), None)
                    ),
                }
                for i, name in enumerate(header)
            ],
            "rows": display_rows(rows),
            "input_count": inputs,
            "output_count": count,
            "schemas": schemas,
        }


def run_studio(config: StudioRun, context: ConnectorContext) -> StudioResult:
    if not context.save_stream:
        raise NodeError("Dataset export storage is unavailable")
    if not config.filename.lower().endswith("." + config.output):
        raise NodeError("The output filename must match the export format")
    try:
        with (
            TemporaryDirectory() as directory,
            closing(connection(directory, context)) as db,
            TemporaryFile() as output,
        ):
            header, inputs, second, count, _ = process(db, config, context)

            def records() -> Iterator[list[Cell]]:
                for index, row in enumerate(stored_rows(db, "current")):
                    if index % 512 == 0:
                        report(context, "Writing export", index, count)
                    yield row

            if config.output == "xlsx":
                if count >= 1048576:
                    raise NodeError(
                        "The result exceeds Excel’s worksheet capacity. Export CSV or JSON."
                    )
                workbook = Workbook(write_only=True)
                sheet = workbook.create_sheet("Data")
                try:

                    def cell(value: Cell):
                        if not isinstance(value, str):
                            return value
                        if len(value) > 32767:
                            raise NodeError(
                                "A value exceeds Excel’s cell length limit. Export CSV or JSON."
                            )
                        result = WriteOnlyCell(sheet, value=value)
                        result.data_type = "s"
                        return result

                    sheet.append([cell(name) for name in header])
                    for row in records():
                        sheet.append([cell(value) for value in row])
                    checkpoint(context)
                    workbook.save(output)
                finally:
                    if sheet._writer and not sheet.closed:
                        sheet.close()
                    for writer in workbook.worksheets:
                        if writer._writer and Path(writer._writer.out).exists():
                            writer._writer.cleanup()
                    workbook.close()
            else:
                wrapper = io.TextIOWrapper(
                    output, encoding="utf-8", newline="", write_through=True
                )
                try:
                    if config.output == "csv":
                        writer = csv.writer(wrapper)
                        writer.writerow([safe_csv_cell(name) for name in header])
                        for row in records():
                            writer.writerow([safe_csv_cell(value) for value in row])
                            check_export_size(output.tell(), context)
                    else:
                        wrapper.write("[")
                        for index, row in enumerate(records()):
                            wrapper.write(
                                ("," if index else "")
                                + json_line(dict(zip(header, row, strict=True)))
                            )
                            check_export_size(output.tell(), context)
                        wrapper.write("]")
                finally:
                    wrapper.detach()
            size = output.tell()
            check_export_size(size, context)
            report(context, "Saving export", count, count)
            output.seek(0)
            artifact = context.save_stream(config.filename, size, output)
            return StudioResult(
                **artifact.model_dump(),
                input_count=inputs,
                second_count=second,
                output_count=count,
            )
    except (OSError, sqlite3.Error) as error:
        checkpoint(context)
        raise NodeError(
            "Dataset processing reached its temporary storage limit or storage is unavailable. Reduce the output or try again."
        ) from error


def safe_csv_cell(value: Cell) -> Cell:
    if isinstance(value, str) and re.fullmatch(
        r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value
    ):
        return value
    return escape_formula(value)


def check_export_size(size: int, context: ConnectorContext) -> None:
    if size > context.studio_export_bytes:
        limit = context.studio_export_bytes
        readable = (
            f"{limit / 1024**2:g} MiB"
            if limit >= 1024**2
            else f"{limit / 1024:g} KiB"
            if limit >= 1024
            else f"{limit} bytes"
        )
        raise NodeError(
            f"Export exceeds the configured {readable} limit. Select fewer columns or filter records."
        )


STUDIO = {"studio.export": Connector(StudioRun, StudioResult, run_studio)}
