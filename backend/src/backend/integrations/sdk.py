from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pydantic import BaseModel, JsonValue
from pydantic_core import ValidationError

from backend.engine.executor import NodeError
from backend.schemas.workflows import HttpConfig


@dataclass(frozen=True)
class ConnectorContext:
    deadline: float
    secret: str | None = None
    http: Callable[[HttpConfig, JsonValue, str], JsonValue] | None = None
    smtp_host: str | None = None
    smtp_port: int = 465
    postgres: tuple[str, int, bool] | None = None
    mysql: tuple[str, int, bool] | None = None
    authorized_http: (
        Callable[[HttpConfig, JsonValue, str, str | None], JsonValue] | None
    ) = None


@dataclass(frozen=True)
class Connector[Config: BaseModel, Output: BaseModel]:
    config: type[Config]
    output: type[Output]
    execute: Callable[[Config, ConnectorContext], Output]
    credential_kind: str | None = None

    def invoke(
        self, params: Mapping[str, JsonValue], context: ConnectorContext
    ) -> JsonValue:
        if self.credential_kind and not context.secret:
            raise NodeError("Integration credential is unavailable")
        try:
            validated = self.config.model_validate(params)
        except ValidationError:
            raise NodeError(
                "Integration parameters do not match the connector schema"
            ) from None
        result = self.execute(validated, context)
        return self.output.model_validate(result).model_dump(mode="json")
