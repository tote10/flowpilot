from base64 import b64encode
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from time import monotonic
from typing import Annotated
from uuid import UUID

import psycopg
import pymysql
from pydantic import Field, JsonValue, StringConstraints, ValidationError

from backend.engine.executor import NodeError
from backend.engine.json_data import json_size
from backend.integrations.sdk import Connector, ConnectorContext
from backend.schemas.workflows import StrictModel

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]


class Filter(StrictModel):
    column: Identifier
    value: str | int | float | bool | None


class ReadRows(StrictModel):
    table: Identifier
    columns: list[Identifier] = Field(min_length=1, max_length=30)
    schema_name: Identifier | None = None
    where: Filter | None = None
    order_by: Identifier | None = None
    limit: int = Field(default=100, ge=1, le=500)


class DatabaseAuth(StrictModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)
    database: Identifier


class Rows(StrictModel):
    columns: list[str]
    rows: list[list[JsonValue]]


def statement(data: ReadRows, quote: str) -> tuple[str, tuple[object, ...]]:
    def identifier(name: str) -> str:
        return f"{quote}{name}{quote}"

    table = identifier(data.table)
    if data.schema_name:
        table = f"{identifier(data.schema_name)}.{table}"
    columns = ", ".join(map(identifier, data.columns))
    query = f"SELECT {columns} FROM {table}"
    params: tuple[object, ...] = ()
    if data.where:
        if data.where.value is None:
            query += f" WHERE {identifier(data.where.column)} IS NULL"
        else:
            query += f" WHERE {identifier(data.where.column)} = %s"
            params = (data.where.value,)
    if data.order_by:
        query += f" ORDER BY {identifier(data.order_by)}"
    return f"{query} LIMIT %s", (*params, data.limit)


def database_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"base64": b64encode(value).decode()}
    raise NodeError("Database returned an unsupported value")


def collect(cursor, data: ReadRows, context: ConnectorContext) -> Rows:
    rows = []
    remaining = 220 * 1024
    for entry in cursor:
        if monotonic() >= context.deadline:
            raise NodeError("Execution time limit exceeded")
        row = [database_value(value) for value in entry]
        try:
            remaining -= json_size(row)
        except ValueError:
            raise NodeError("Database returned an invalid or oversized row") from None
        if remaining < 0:
            raise NodeError("Database result exceeds its size limit")
        rows.append(row)
    return Rows(columns=data.columns, rows=rows)


def prepare(
    context: ConnectorContext, host: tuple[str, int, bool] | None
) -> tuple[DatabaseAuth, str, int, bool, int]:
    if host is None:
        raise NodeError("Installation database connector endpoint is not configured")
    try:
        auth = DatabaseAuth.model_validate_json(context.secret or "")
    except ValidationError:
        raise NodeError("Invalid database credential") from None
    timeout = min(5, int(context.deadline - monotonic()))
    if timeout < 1:
        raise NodeError("Execution time limit exceeded")
    return auth, *host, timeout


def postgres_rows(data: ReadRows, context: ConnectorContext) -> Rows:
    auth, host, port, tls, timeout = prepare(context, context.postgres)
    query, params = statement(data, '"')
    try:
        with (
            psycopg.connect(
                host=host,
                port=port,
                dbname=auth.database,
                user=auth.username,
                password=auth.password,
                connect_timeout=timeout,
                sslmode="verify-full" if tls else "disable",
                sslrootcert="system" if tls else None,
                options=f"-c default_transaction_read_only=on -c statement_timeout={timeout * 1000}",
            ) as connection,
            connection.cursor(name="flowpilot_read") as cursor,
        ):
            cursor.itersize = 25
            cursor.execute(query, params)
            return collect(cursor, data, context)
    except psycopg.Error:
        raise NodeError("PostgreSQL read failed") from None


def mysql_rows(data: ReadRows, context: ConnectorContext) -> Rows:
    auth, host, port, tls, timeout = prepare(context, context.mysql)
    query, params = statement(data, "`")
    try:
        with (
            pymysql.connect(
                host=host,
                port=port,
                database=auth.database,
                user=auth.username,
                password=auth.password,
                connect_timeout=timeout,
                read_timeout=timeout,
                write_timeout=timeout,
                ssl_verify_cert=True if tls else None,
                ssl_verify_identity=True if tls else None,
                ssl_disabled=not tls,
                cursorclass=pymysql.cursors.SSCursor,
            ) as connection,
            connection.cursor() as cursor,
        ):
            cursor.execute(f"SET SESSION MAX_EXECUTION_TIME = {timeout * 1000}")
            cursor.execute("START TRANSACTION READ ONLY")
            cursor.execute(query, params)
            return collect(cursor, data, context)
    except pymysql.MySQLError:
        raise NodeError("MySQL read failed") from None


SQL = {
    "postgres.read_rows": Connector(ReadRows, Rows, postgres_rows, "postgres_login"),
    "mysql.read_rows": Connector(ReadRows, Rows, mysql_rows, "mysql_login"),
}
