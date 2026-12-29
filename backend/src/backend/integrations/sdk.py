from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

from pydantic import BaseModel, JsonValue
from pydantic_core import ValidationError

from backend.core.smtp import SMTPMode
from backend.engine.executor import NodeError
from backend.schemas.workflows import HttpConfig, StrictModel


class StoredArtifact(StrictModel):
    file_id: UUID
    filename: str
    media_type: str
    size: int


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
    read_file: Callable[[UUID], bytes] | None = None
    save_file: Callable[[str, bytes], StoredArtifact] | None = None
    form_http: Callable[[str, dict[str, str]], JsonValue] | None = None
    probe_http: Callable[[str], JsonValue] | None = None
    ocr_endpoint: str | None = None
    open_file: Callable[[UUID], AbstractContextManager[BinaryIO]] | None = None
    pdf_font_path: str | None = None
    binary_http: Callable[[str, BinaryIO], JsonValue] | None = None
    smtp_tls_mode: SMTPMode = "implicit"
    save_stream: Callable[[str, int, BinaryIO], StoredArtifact] | None = None
    cancelled: Callable[[], bool] | None = None
    progress: Callable[[str, int, int | None], None] | None = None
    studio_max_columns: int = 256
    studio_scratch_bytes: int = 256 * 1024**2
    studio_export_bytes: int = 64 * 1024**2
    studio_record_bytes: int = 1024**2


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
        except ValidationError as exc:
            issues = exc.errors(include_input=False, include_context=False)[:3]
            paths = ", ".join(
                ".".join(map(str, item["loc"])) or "parameters" for item in issues
            )
            raise NodeError(
                f"Integration parameters do not match the connector schema. Check: {paths}"
            ) from None
        try:
            result = self.execute(validated, context)
            return self.output.model_validate(result).model_dump(mode="json")
        except ValidationError:
            raise NodeError(
                "Integration returned data outside its output schema"
            ) from None
