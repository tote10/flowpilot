from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from tempfile import SpooledTemporaryFile
from typing import BinaryIO
from uuid import UUID

from cryptography.exceptions import InvalidTag
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.core.security import credential_context, decrypt
from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext, StoredArtifact
from backend.models.security import Credential
from backend.schemas.workflows import HttpConfig, IntegrationConfig
from backend.services.files import (
    FILE_CHUNK_BYTES,
    file_chunks,
    find_file,
    store_file,
    store_upload,
)


def get_credential(
    db: Session,
    workspace_id: UUID,
    config: IntegrationConfig,
    kind: str | None,
) -> Credential | None:
    if kind is None:
        if config.credential_id is not None:
            raise NodeError("This connector does not accept credentials")
        return None
    credential = db.scalar(
        select(Credential).where(
            Credential.id == config.credential_id,
            Credential.workspace_id == workspace_id,
            Credential.kind == kind,
        )
    )
    if credential is None:
        raise NodeError("Connector credential is missing or has the wrong kind")
    return credential


@contextmanager
def open_workspace_file(
    db: Session, workspace_id: UUID, file_id: UUID
) -> Iterator[BinaryIO]:
    item = find_file(db, workspace_id, file_id, lock="read")
    if item is None:
        raise NodeError("Workspace file is missing or expired")
    with SpooledTemporaryFile(max_size=FILE_CHUNK_BYTES) as stream:
        for chunk in file_chunks(db, item):
            stream.write(chunk)
        db.commit()
        stream.seek(0)
        yield stream


def run_connector(
    config: IntegrationConfig,
    params: dict[str, JsonValue],
    *,
    db: Session,
    workspace_id: UUID,
    key: bytes | None,
    deadline: float,
    http: Callable[[HttpConfig, JsonValue, str], JsonValue],
    smtp_host: str | None,
    smtp_port: int,
    postgres: tuple[str, int, bool] | None,
    mysql: tuple[str, int, bool] | None,
    authorized_http: Callable[[HttpConfig, JsonValue, str, str | None], JsonValue],
    form_http: Callable[[str, dict[str, str]], JsonValue],
    probe_http: Callable[[str], JsonValue],
    ocr_endpoint: str | None,
    settings: Settings | None = None,
    binary_http: Callable[[str, BinaryIO], JsonValue] | None = None,
    cancelled: Callable[[], bool] | None = None,
    progress: Callable[[str, int, int | None], None] | None = None,
    before_stream_commit: Callable[[], None] | None = None,
) -> JsonValue:
    connector = CONNECTORS.get(config.connector)
    if connector is None:
        raise NodeError("Unknown connector")
    credential = get_credential(db, workspace_id, config, connector.credential_kind)
    secret = None
    if credential is not None:
        if key is None:
            raise NodeError("Credential encryption key is unavailable")
        associated = credential_context(workspace_id, credential.id, credential.kind)
        try:
            secret = decrypt(credential.ciphertext, key, associated).decode()
        except (InvalidTag, UnicodeDecodeError):
            raise NodeError("Credential could not be opened") from None
    db.commit()

    def open_file(file_id: UUID) -> AbstractContextManager[BinaryIO]:
        return open_workspace_file(db, workspace_id, file_id)

    def read_file(file_id: UUID) -> bytes:
        with open_file(file_id) as stream:
            return stream.read()

    def save_file(filename: str, value: bytes) -> StoredArtifact:
        item = store_file(db, workspace_id, filename, value, settings)
        return StoredArtifact(
            file_id=item.id,
            filename=item.filename,
            media_type=item.media_type,
            size=item.size,
        )

    def save_stream(filename: str, size: int, value: BinaryIO) -> StoredArtifact:
        if not settings:
            raise NodeError("Dataset export storage is unavailable")
        item = store_upload(
            db,
            workspace_id,
            filename,
            size,
            value,
            settings,
            generated_max_bytes=settings.studio_export_bytes,
        )
        if before_stream_commit:
            before_stream_commit()
        return StoredArtifact(
            file_id=item.id,
            filename=item.filename,
            media_type=item.media_type,
            size=item.size,
        )

    try:
        result = connector.invoke(
            params,
            ConnectorContext(
                deadline=deadline,
                secret=secret,
                http=http,
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                smtp_tls_mode=settings.smtp_tls_mode if settings else "implicit",
                postgres=postgres,
                mysql=mysql,
                authorized_http=authorized_http,
                read_file=read_file,
                save_file=save_file,
                save_stream=save_stream,
                cancelled=cancelled,
                progress=progress,
                form_http=form_http,
                probe_http=probe_http,
                ocr_endpoint=ocr_endpoint,
                open_file=open_file,
                binary_http=binary_http,
                pdf_font_path=settings.pdf_font_path if settings else None,
                studio_max_columns=settings.studio_max_columns if settings else 256,
                studio_scratch_bytes=settings.studio_scratch_bytes if settings else 256 * 1024**2,
                studio_export_bytes=settings.studio_export_bytes if settings else 64 * 1024**2,
                studio_record_bytes=settings.studio_record_bytes if settings else 1024**2,
            ),
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
