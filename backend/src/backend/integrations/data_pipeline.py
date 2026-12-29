"""Bounded and schema-independent table operations for workflows and guided tools."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from math import isfinite
from operator import add, eq, ge, gt, le, lt, mul, sub, truediv
from typing import Annotated, Literal

from pydantic import Field

from backend.engine.executor import NodeError
from backend.engine.json_data import json_size
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.table_ops import (
    CleanTable,
    Column,
    GroupTable,
    Measure,
    Rows,
    clean,
    convert,
    group,
)
from backend.integrations.tabular import MAX_COLUMNS, Cell, Table, validate_row
from backend.schemas.workflows import StrictModel


class Rule(StrictModel):
    column: Column
    comparison: Literal["eq", "ne", "gt", "ge", "lt", "le", "contains", "blank"]
    value: Cell = None
    type: Literal[
        "raw",
        "text",
        "integer",
        "number",
        "boolean",
        "date",
        "timestamp",
        "currency",
        "percentage",
    ] = "raw"


class RuleGroup(StrictModel):
    mode: Literal["all", "any"] = "all"
    conditions: list[Rule | RuleGroup] = Field(min_length=1, max_length=12)


class FilterOperation(StrictModel):
    operation: Literal["filter"]
    condition: RuleGroup


class ColumnOperation(StrictModel):
    operation: Literal["select", "deduplicate", "require"]
    columns: list[Column] = Field(min_length=1, max_length=MAX_COLUMNS)
    keep: Literal["first", "last"] = "first"


class RenameOperation(StrictModel):
    operation: Literal["rename"]
    column: Column
    name: Column


class EditOperation(StrictModel):
    operation: Literal["fill", "replace", "normalize", "convert"]
    column: Column
    value: Cell = None
    replacement: Cell = None
    normalization: Literal["trim", "lower", "upper", "collapse"] = "trim"
    type: Literal[
        "text",
        "integer",
        "number",
        "boolean",
        "date",
        "timestamp",
        "currency",
        "percentage",
    ] = "text"


class DeriveOperation(StrictModel):
    operation: Literal["calculate", "combine"]
    left: Column
    right: Column
    name: Column
    operator: Literal["add", "subtract", "multiply", "divide"] = "add"
    separator: str = Field(default=" ", max_length=100)


class SplitOperation(StrictModel):
    operation: Literal["split"]
    column: Column
    names: list[Column] = Field(min_length=2, max_length=12)
    separator: str = Field(min_length=1, max_length=100)


class SortOperation(StrictModel):
    operation: Literal["sort"]
    column: Column
    descending: bool = False
    type: Literal[
        "raw",
        "text",
        "integer",
        "number",
        "boolean",
        "date",
        "timestamp",
        "currency",
        "percentage",
    ] = "raw"


class GroupOperation(StrictModel):
    operation: Literal["group"]
    group_by: list[Column] = Field(default_factory=list, max_length=10)
    measures: list[Measure] = Field(min_length=1, max_length=20)


Operation = Annotated[
    FilterOperation
    | ColumnOperation
    | RenameOperation
    | EditOperation
    | DeriveOperation
    | SplitOperation
    | SortOperation
    | GroupOperation,
    Field(discriminator="operation"),
]


class PipelineInput(StrictModel):
    rows: Rows
    header: bool = True
    operations: list[Operation] = Field(default_factory=list, max_length=24)


class ColumnInfo(StrictModel):
    name: str
    type: Literal["empty", "text", "integer", "number", "boolean", "date"]


class PipelineResult(Table):
    columns: list[ColumnInfo]
    input_count: int
    output_count: int


def blank(value: Cell) -> bool:
    return value is None or value == ""


def dedup_key(values: Iterable[Cell]) -> tuple[tuple[str, Cell], ...] | None:
    cells = tuple(values)
    if any(
        value is None or (isinstance(value, str) and not value.strip())
        for value in cells
    ):
        return None
    return tuple(
        (
            type(value).__name__,
            0.0 if type(value) is float and value == 0.0 else value,
        )
        for value in cells
    )


def typed(value: Cell, kind: str) -> Cell:
    if kind == "raw" or blank(value):
        return value
    if kind == "date":
        if not isinstance(value, str):
            raise ValueError
        return date.fromisoformat(value).isoformat()
    if kind == "timestamp":
        if not isinstance(value, str):
            raise ValueError
        timestamp = datetime.fromisoformat(value)
        return (
            timestamp.replace(tzinfo=UTC)
            if timestamp.tzinfo is None
            else timestamp.astimezone(UTC)
        ).isoformat()
    if kind in {"currency", "percentage"} and isinstance(value, str):
        stripped = value.strip()
        if kind == "currency":
            stripped = re.sub(r"^([+-]?)(?:[$€£¥]|[A-Z]{3}\s+)\s*", r"\1", stripped)
        else:
            stripped = stripped.removesuffix("%").strip()
        if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", stripped):
            stripped = stripped.replace(",", "")
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", stripped):
            raise ValueError
        return convert(stripped, "number")
    return convert(value, "number" if kind in {"currency", "percentage"} else kind)


def header_index(header: list[str], name: str) -> int:
    try:
        return header.index(name)
    except ValueError:
        raise NodeError(f"Unknown column: {name}") from None


def predicate(
    group: RuleGroup, header: list[str], depth: int = 0
) -> Callable[[list[Cell]], bool]:
    if depth >= 4:
        raise NodeError("Filter groups may nest up to four levels")

    def rule_predicate(rule: Rule) -> Callable[[list[Cell]], bool]:
        index = header_index(header, rule.column)
        comparison = rule.comparison
        if comparison == "blank":
            return lambda row: blank(row[index])
        expected = typed(rule.value, rule.type)

        def match(row: list[Cell]) -> bool:
            current = typed(row[index], rule.type)
            if comparison in {"eq", "ne"}:
                equal = (blank(current) and blank(expected)) or (
                    type(current) is type(expected) and eq(current, expected)
                )
                return equal if comparison == "eq" else not equal
            if blank(current) or blank(expected):
                return False
            if comparison == "contains":
                return (
                    isinstance(current, str)
                    and isinstance(expected, str)
                    and expected in current
                )
            compatible_numbers = type(current) in {int, float} and type(expected) in {
                int,
                float,
            }
            if not compatible_numbers and (
                not isinstance(current, str) or not isinstance(expected, str)
            ):
                raise ValueError
            return {"gt": gt, "ge": ge, "lt": lt, "le": le}[comparison](
                current, expected
            )

        return match

    checks = [
        predicate(child, header, depth + 1)
        if isinstance(child, RuleGroup)
        else rule_predicate(child)
        for child in group.conditions
    ]
    combine = all if group.mode == "all" else any
    return lambda row: combine(check(row) for check in checks)


def inferred(
    values: list[Cell],
) -> Literal["empty", "text", "integer", "number", "boolean", "date"]:
    populated = [value for value in values if not blank(value)]
    if not populated:
        return "empty"
    for kind in ("boolean", "integer", "number", "date"):
        if kind == "boolean" and not all(
            type(value) is bool
            or isinstance(value, str)
            and value.lower() in {"true", "false"}
            for value in populated
        ):
            continue
        try:
            for value in populated:
                if (
                    isinstance(value, str)
                    and kind in {"integer", "number"}
                    and value.lstrip("+-").startswith("0")
                    and not value.lstrip("+-").startswith("0.")
                    and len(value.lstrip("+-")) > 1
                ):
                    raise ValueError
                typed(value, kind)
            return kind
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    return "text"


def apply_operation(
    header: list[str],
    rows: list[list[Cell]],
    operation: Operation,
    context: ConnectorContext,
) -> tuple[list[str], list[list[Cell]]]:
    if isinstance(operation, GroupOperation):
        result = group(
            GroupTable(
                rows=[header, *rows],
                group_by=operation.group_by,
                measures=operation.measures,
            ),
            context,
        )
        names, *records = result.rows
        return [str(name) for name in names], records
    if isinstance(operation, FilterOperation):
        check = predicate(operation.condition, header)
        return header, [row for row in rows if check(row)]
    if isinstance(operation, ColumnOperation):
        indices = [header_index(header, name) for name in operation.columns]
        if operation.operation == "select":
            return operation.columns, [
                [row[index] for index in indices] for row in rows
            ]
        if operation.operation == "require":
            for number, row in enumerate(rows, 1):
                if any(blank(row[i]) for i in indices):
                    raise NodeError(f"Record {number} is missing a required value")
            return header, rows
        seen: set[tuple[tuple[str, Cell], ...]] = set()
        unique = []
        records = reversed(rows) if operation.keep == "last" else iter(rows)
        for row in records:
            key = dedup_key(row[i] for i in indices)
            if key is None:
                unique.append(row)
            elif key not in seen:
                seen.add(key)
                unique.append(row)
        if operation.keep == "last":
            unique.reverse()
        return header, unique
    if isinstance(operation, DeriveOperation):
        left = header_index(header, operation.left)
        right = header_index(header, operation.right)
        calculate = {"add": add, "subtract": sub, "multiply": mul, "divide": truediv}[
            operation.operator
        ]

        def derive(row: list[Cell]) -> Cell:
            if operation.operation == "combine":
                return operation.separator.join(
                    "" if value is None else str(value)
                    for value in (row[left], row[right])
                )
            if blank(row[left]) or blank(row[right]):
                return None
            value = calculate(
                float(typed(row[left], "number")), float(typed(row[right], "number"))
            )
            if not isfinite(value):
                raise ValueError
            return value

        return [*header, operation.name], [[*row, derive(row)] for row in rows]

    index = header_index(header, operation.column)
    if isinstance(operation, RenameOperation):
        return [
            operation.name if i == index else name for i, name in enumerate(header)
        ], rows
    if isinstance(operation, SortOperation):
        return header, sorted(
            (row for row in rows if not blank(row[index])),
            key=lambda row: typed(row[index], operation.type),
            reverse=operation.descending,
        ) + [row for row in rows if blank(row[index])]
    if isinstance(operation, SplitOperation):

        def split(row: list[Cell]) -> list[Cell]:
            value = row[index]
            parts = (
                []
                if value is None
                else str(value).split(operation.separator, len(operation.names) - 1)
            )
            return [*row, *parts, *([None] * (len(operation.names) - len(parts)))]

        return [*header, *operation.names], [split(row) for row in rows]

    remaining_growth = 262144

    def edit(value: Cell) -> Cell:
        nonlocal remaining_growth
        if operation.operation == "fill":
            return operation.value if blank(value) else value
        if operation.operation == "convert":
            return typed(value, operation.type)
        if operation.operation == "replace":
            if (
                isinstance(value, str)
                and isinstance(operation.value, str)
                and isinstance(operation.replacement, str)
                and operation.value
            ):
                count = value.count(operation.value)
                growth = len(operation.replacement) - len(operation.value)
                remaining_growth -= count * max(0, growth)
                if remaining_growth < 0 or len(value) + count * growth > 262144:
                    raise NodeError("Text replacement would exceed the cell size limit")
                return value.replace(operation.value, operation.replacement)
            return (
                operation.replacement
                if type(value) is type(operation.value) and value == operation.value
                else value
            )
        if not isinstance(value, str):
            return value
        return {
            "trim": str.strip,
            "lower": str.lower,
            "upper": str.upper,
            "collapse": lambda text: " ".join(text.split()),
        }[operation.normalization](value)

    return header, [
        [edit(cell) if i == index else cell for i, cell in enumerate(row)]
        for row in rows
    ]


def pipeline(data: PipelineInput, context: ConnectorContext) -> PipelineResult:
    if data.header:
        raw, *rows = data.rows
    else:
        raw = [f"Column {index + 1}" for index in range(len(data.rows[0]))]
        rows = data.rows
    input_count = len(rows)
    try:
        if json_size([raw, *rows]) > 240 * 1024:
            raise ValueError
    except ValueError:
        raise NodeError(
            "Data is too large or invalid. Read a smaller input window."
        ) from None
    if (
        not raw
        or any(not isinstance(name, str) or not name.strip() for name in raw)
        or len(set(raw)) != len(raw)
    ):
        raise NodeError("Use unique, nonempty text column names in the first row")
    header = list(raw)
    for index, row in enumerate(rows):
        validate_row(row, index, context)
        if len(row) != len(header):
            raise NodeError(f"Record {index + 1} has a different width than the header")
    for index, operation in enumerate(data.operations, 1):
        validate_row(header, 0, context)
        try:
            header, rows = apply_operation(header, rows, operation, context)
            if len(header) > MAX_COLUMNS or len(set(header)) != len(header):
                raise NodeError(
                    "Output column names must be unique and within the column limit"
                )
            if json_size([header, *rows]) > 224 * 1024:
                raise NodeError(
                    "Results are too large. Select fewer input rows or columns."
                )
        except NodeError as issue:
            raise NodeError(
                f"Operation {index} ({operation.operation}): {issue}"
            ) from None
        except (ValueError, TypeError, KeyError, ArithmeticError):
            raise NodeError(
                f"Operation {index} ({operation.operation}) could not use the supplied values. Check their types, sizes and division operands."
            ) from None
    return PipelineResult(
        rows=[header, *rows],
        input_count=input_count,
        output_count=len(rows),
        columns=[
            ColumnInfo(name=name, type=inferred([row[i] for row in rows]))
            for i, name in enumerate(header)
        ],
    )


class JoinInput(StrictModel):
    rows: Rows
    right: Rows
    left_key: Column
    right_key: Column
    mode: Literal["inner", "left"] = "inner"
    right_suffix: str = Field(default=" (right)", min_length=1, max_length=24)


def join(data: JoinInput, context: ConnectorContext) -> Table:
    left = pipeline(PipelineInput(rows=data.rows), context)
    right = pipeline(PipelineInput(rows=data.right), context)
    left_header, *left_rows = left.rows
    right_header, *right_rows = right.rows
    left_index = header_index(left_header, data.left_key)
    right_index = header_index(right_header, data.right_key)
    indices = [i for i in range(len(right_header)) if i != right_index]
    names = [right_header[i] for i in indices]
    header = [
        *left_header,
        *(name + data.right_suffix if name in left_header else name for name in names),
    ]
    if len(header) > MAX_COLUMNS or len(set(header)) != len(header):
        raise NodeError(
            "Joined column names must be unique and within the column limit"
        )
    by_key: dict[tuple, list[list[Cell]]] = {}
    for row in right_rows:
        value = row[right_index]
        if not blank(value):
            by_key.setdefault((type(value), value), []).append(
                [row[i] for i in indices]
            )
    result = [header]
    remaining = 224 * 1024 - json_size(header)
    for row in left_rows:
        value = row[left_index]
        matches = by_key.get((type(value), value), [])
        if not matches and data.mode == "left":
            matches = [[None] * len(indices)]
        for other in matches:
            validate_row(header, len(result), context)
            combined = [*row, *other]
            try:
                remaining -= json_size(combined) + 1
            except ValueError:
                remaining = -1
            if remaining < 0:
                raise NodeError(
                    "Join output is too large. Filter the input tables before joining."
                )
            result.append(combined)
    return Table(rows=result)


class CombineOptions(StrictModel):
    mode: Literal["append", "inner", "left"] = "append"
    left_key: Column | None = None
    right_key: Column | None = None


class CombineInput(CombineOptions):
    rows: Rows
    right: Rows


def combine_tables(data: CombineInput, context: ConnectorContext) -> Table:
    if data.mode == "append":
        return clean(
            CleanTable(rows=data.rows, append=[data.right], trim=False), context
        )
    if not data.left_key or not data.right_key:
        raise NodeError("Choose a key column from each dataset")
    return join(
        JoinInput(
            rows=data.rows,
            right=data.right,
            left_key=data.left_key,
            right_key=data.right_key,
            mode=data.mode,
        ),
        context,
    )


DATA_PIPELINE = {
    "table.pipeline": Connector(PipelineInput, PipelineResult, pipeline),
    "table.join": Connector(JoinInput, Table, join),
    "table.combine": Connector(CombineInput, Table, combine_tables),
}
