from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import (
    MAX_COLUMNS,
    MAX_ROWS,
    Cell,
    Table,
    validate_row,
)
from backend.schemas.workflows import StrictModel

Column = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Row = Annotated[list[Cell], Field(max_length=MAX_COLUMNS)]
Rows = Annotated[list[Row], Field(min_length=1, max_length=MAX_ROWS)]


class Filter(StrictModel):
    column: Column
    operator: Literal["equals", "not_equals", "contains"] = "equals"
    value: Cell


class Conversion(StrictModel):
    column: Column
    type: Literal["text", "integer", "number", "boolean"]


class CleanTable(StrictModel):
    rows: Rows
    append: list[Rows] = Field(default_factory=list, max_length=8)
    columns: list[Column] = Field(default_factory=list, max_length=MAX_COLUMNS)
    required: list[Column] = Field(default_factory=list, max_length=MAX_COLUMNS)
    deduplicate_by: list[Column] = Field(default_factory=list, max_length=MAX_COLUMNS)
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    convert: list[Conversion] = Field(default_factory=list, max_length=MAX_COLUMNS)
    trim: bool = True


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

    result = [[header[index] for index in projected]]
    seen: set[tuple[tuple[str, Cell], ...]] = set()
    index = 1
    for table in [data.rows, *data.append]:
        if table[0] != header:
            raise NodeError("Appended tables must have the same header and order")
        for source in table[1:]:
            validate_row(source, index, context)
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
            result.append([row[i] for i in projected])
    return Table(rows=result)


TABLE_OPS = {"table.clean": Connector(CleanTable, Table, clean)}
