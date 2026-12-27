from math import isfinite
from operator import ge, gt, le, lt
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from backend.engine.executor import NodeError
from backend.engine.json_data import json_size
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import (
    MAX_READ_COLUMNS,
    MAX_READ_ROWS,
    Cell,
    Table,
    validate_row,
)
from backend.schemas.workflows import StrictModel

Column = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Row = Annotated[list[Cell], Field(max_length=MAX_READ_COLUMNS)]
Rows = Annotated[list[Row], Field(min_length=1, max_length=MAX_READ_ROWS)]


class Filter(StrictModel):
    column: Column
    operator: Literal["equals", "not_equals", "contains", "gt", "ge", "lt", "le"] = (
        "equals"
    )
    value: Cell


class SortColumn(StrictModel):
    column: Column
    descending: bool = False


class Conversion(StrictModel):
    column: Column
    type: Literal["text", "integer", "number", "boolean"]


class CleanTable(StrictModel):
    rows: Rows
    append: list[Rows] = Field(default_factory=list, max_length=8)
    columns: list[Column] = Field(default_factory=list, max_length=MAX_READ_COLUMNS)
    required: list[Column] = Field(default_factory=list, max_length=MAX_READ_COLUMNS)
    deduplicate_by: list[Column] = Field(\n        default_factory=list, max_length=MAX_READ_COLUMNS\n    )
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    convert: list[Conversion] = Field(default_factory=list, max_length=MAX_READ_COLUMNS)
    trim: bool = True
    sort: list[SortColumn] = Field(default_factory=list, max_length=8)


def convert(value: Cell, target: str) -> Cell:
    if value is None or value == "":
        return None
    if target == "text":
        return str(value)
    if target == "boolean":
        return {"true": True, "false": False, "1": True, "0": False}[str(value).lower()]
    if isinstance(value, bool):
        raise TypeError
    if target == "integer":
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        return int(value)
    number = float(value)
    if not -float("inf") < number < float("inf"):
        raise ValueError
    return number


def matches(value: Cell, condition: Filter) -> bool:
    if condition.operator == "contains":
        return (
            isinstance(value, str)
            and isinstance(condition.value, str)
            and condition.value in value
        )
    if condition.operator in {"gt", "ge", "lt", "le"}:
        if type(value) not in {int, float} or type(condition.value) not in {int, float}:
            raise NodeError("Ordered table filters require numeric cells and operands")
        return {"gt": gt, "ge": ge, "lt": lt, "le": le}[condition.operator](
            value, condition.value
        )
    equal = type(value) is type(condition.value) and value == condition.value
    return equal if condition.operator == "equals" else not equal


def clean(data: CleanTable, context: ConnectorContext) -> Table:
    header = data.rows[0]
    if (
        not header
        or any(not isinstance(cell, str) or not cell.strip() for cell in header)
        or len(set(header)) != len(header)
    ):
        raise NodeError("Table header must contain unique nonempty column names")
    indices = {cell: index for index, cell in enumerate(header)}

    def column(name: Column) -> int:
        if name not in indices:
            raise NodeError("Table rule references an unknown column")
        return indices[name]

    projected = (
        [column(name) for name in data.columns]
        if data.columns
        else list(range(len(header)))
    )
    if len(set(projected)) != len(projected):
        raise NodeError("Output columns must be unique")
    required = [column(name) for name in data.required]
    keys = [column(name) for name in data.deduplicate_by]
    filters = [(column(rule.column), rule) for rule in data.filters]
    conversions = [(column(rule.column), rule.type) for rule in data.convert]
    if len({index for index, _ in conversions}) != len(conversions):
        raise NodeError("A table column may only have one conversion")

    result: list[list[Cell]] = []
    sort = [(column(rule.column), rule.descending) for rule in data.sort]
    seen: set[tuple[tuple[str, Cell], ...]] = set()
    index = 1
    for table in [data.rows, *data.append]:
        if table[0] != header:
            raise NodeError("Appended tables must have the same header and order")
        for source in table[1:]:
            validate_row(
                source,\n                index,\n                context,\n                max_rows=MAX_READ_ROWS,\n                max_columns=MAX_READ_COLUMNS,
            )
            index += 1
            if len(source) != len(header):
                raise NodeError("Table rows must match the header width")
            row = [
                cell.strip() if data.trim and isinstance(cell, str) else cell
                for cell in source
            ]
            if not all(matches(row[i], rule) for i, rule in filters):
                continue
            if any(row[i] is None or row[i] == "" for i in required):
                raise NodeError("Table row is missing a required value")
            try:
                for i, target in conversions:
                    row[i] = convert(row[i], target)
            except (ValueError, TypeError, OverflowError, KeyError):
                raise NodeError("Table cell could not be converted") from None
            if keys:
                key = tuple((type(row[i]).__name__, row[i]) for i in keys)
                if key in seen:
                    continue
                seen.add(key)
            result.append(row)
    for index, descending in reversed(sort):
        populated = [row for row in result if row[index] is not None]
        blanks = [row for row in result if row[index] is None]
        try:
            populated.sort(key=lambda row: row[index], reverse=descending)
        except TypeError:
            raise NodeError(
                "Sort columns must contain comparable values. Convert the column first."
            ) from None
        result = populated + blanks
    output = [
        [header[i] for i in projected],
        *[[row[i] for i in projected] for row in result],
    ]
    try:
        if json_size(output) > 224 * 1024:
            raise NodeError(\n                "Cleaned table is too large. Filter rows or select fewer columns."\n            )
    except ValueError:
        raise NodeError(\n            "Cleaned table contains values that cannot be serialized"\n        ) from None
    return Table(rows=output)


class Measure(StrictModel):
    name: Column
    operation: Literal["count", "sum", "average", "min", "max"]
    column: Column | None = None


class GroupTable(StrictModel):
    rows: Rows
    group_by: list[Column] = Field(default_factory=list, max_length=10)
    measures: list[Measure] = Field(min_length=1, max_length=20)


def group(data: GroupTable, context: ConnectorContext) -> Table:
    header = data.rows[0]
    output = [*data.group_by, *(measure.name for measure in data.measures)]
    if len(set(header)) != len(header) or len(set(output)) != len(output):
        raise NodeError("Group input and output columns must be unique")
    try:
        keys = [header.index(name) for name in data.group_by]
        columns = [
            header.index(measure.column) if measure.column is not None else None
            for measure in data.measures
        ]
    except ValueError:
        raise NodeError("Grouping references an unknown column") from None
    if any(
        column is None and measure.operation != "count"
        for measure, column in zip(data.measures, columns, strict=True)
    ):
        raise NodeError("Numeric aggregation requires a column")
    groups: dict[tuple[tuple[str, Cell], ...], list[list[Cell]]] = {}
    if not keys:
        groups[()] = []
    for index, row in enumerate(data.rows[1:], start=1):
        validate_row(row, index, context)
        if len(row) != len(header):
            raise NodeError("Table rows must match the header width")
        key = tuple((type(row[i]).__name__, row[i]) for i in keys)
        groups.setdefault(key, []).append(row)
    result: list[list[Cell]] = [output]
    for key, rows in groups.items():
        validate_row(result[0], len(result) - 1, context)
        cells: list[Cell] = [value for _, value in key]
        for measure, column in zip(data.measures, columns, strict=True):
            if column is None:
                cells.append(len(rows))
                continue
            values = [row[column] for row in rows if row[column] is not None]
            if measure.operation == "count":
                cells.append(len(values))
                continue
            if any(type(value) not in {int, float} for value in values):
                raise NodeError(
                    "Numeric aggregation requires numeric cells. Convert the column first."
                )
            try:
                value = aggregate(measure.operation, values)
                if value is not None and not isfinite(value):
                    raise OverflowError
            except OverflowError:
                raise NodeError(
                    "Numeric aggregate exceeds the supported range"
                ) from None
            cells.append(value)
        result.append(cells)
    return Table(rows=result)


def aggregate(operation: str, values: list) -> int | float | None:
    if operation == "sum":
        return sum(values)
    if not values:
        return None
    if operation == "average":
        return sum(values) / len(values)
    return min(values) if operation == "min" else max(values)


TABLE_OPS = {
    "table.clean": Connector(CleanTable, Table, clean),
    "table.group": Connector(GroupTable, Table, group),
}
