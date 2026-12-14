from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import BinaryIO, Literal
from uuid import UUID

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session, undefer

from backend.core.config import Settings
from backend.engine.executor import NodeError
from backend.integrations.tabular import MAX_BYTES
from backend.models.files import WorkspaceFile, WorkspaceFileChunk
from backend.models.security import Workspace

FILE_LIMIT = 128
FILE_CHUNK_BYTES = 256 * 1024
FILE_RETENTION = timedelta(days=7)
MEDIA_TYPES = {
    ".csv": "text/csv",
    ".json": "application/json",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".eml": "message/rfc822",
}


def validate_filename(filename: str) -> str:
    media_type = MEDIA_TYPES.get(PurePath(filename).suffix.lower())
    if (
        media_type is None
        or not 1 <= len(filename) <= 120
        or filename != filename.strip()
        or any(
            not character.isprintable() or character in "/\\" for character in filename
        )
    ):
        raise NodeError("Use a CSV, XLSX, JSON, PDF, EML, PNG or JPEG filename")
    return media_type


def allocate_file(
    db: Session,
    workspace_id: UUID,
    filename: str,
    size: int,
    content: bytes,
    settings: Settings | None,
    *,
    chunked: bool = False,
    generated_max_bytes: int | None = None,
) -> WorkspaceFile:
    media_type = validate_filename(filename)
    maximum = generated_max_bytes or (
        settings.file_max_bytes if settings else MAX_BYTES
    )
    if not 0 < size <= maximum:
        raise NodeError(f"File must contain between 1 and {maximum} bytes")
    db.get(Workspace, workspace_id, with_for_update=True)
    count, used = db.execute(
        select(func.count(), func.coalesce(func.sum(WorkspaceFile.size), 0)).where(
            WorkspaceFile.workspace_id == workspace_id
        )
    ).one()
    if count >= FILE_LIMIT or (
        settings and used + size > settings.file_workspace_bytes
    ):
        raise NodeError("Workspace file quota reached")
    now = datetime.now(UTC)
    item = WorkspaceFile(
        workspace_id=workspace_id,
        filename=filename,
        media_type=media_type,
        size=size,
        content=content,
        chunked=chunked,
        created_at=now,
        expires_at=now
        + (
            timedelta(days=settings.file_retention_days) if settings else FILE_RETENTION
        ),
    )
    db.add(item)
    db.flush()
    return item


def store_file(
    db: Session,
    workspace_id: UUID,
    filename: str,
    content: bytes,
    settings: Settings | None = None,
) -> WorkspaceFile:
    return allocate_file(db, workspace_id, filename, len(content), content, settings)


def store_upload(
    db: Session,
    workspace_id: UUID,
    filename: str,
    size: int,
    stream: BinaryIO,
    settings: Settings,
    *,
    generated_max_bytes: int | None = None,
) -> WorkspaceFile:
    item = allocate_file(
        db,
        workspace_id,
        filename,
        size,
        b"",
        settings,
        chunked=True,
        generated_max_bytes=generated_max_bytes,
    )
    for sequence, chunk in enumerate(iter(lambda: stream.read(FILE_CHUNK_BYTES), b"")):
        db.execute(
            insert(WorkspaceFileChunk).values(
                file_id=item.id, sequence=sequence, content=chunk
            )
        )
    return item


def file_chunks(db: Session, item: WorkspaceFile) -> Iterator[bytes]:
    if not item.chunked:
        yield item.content
        return
    query = (
        select(WorkspaceFileChunk.content)
        .where(WorkspaceFileChunk.file_id == item.id)
        .order_by(WorkspaceFileChunk.sequence)
        .execution_options(yield_per=2)
    )
    chunks = db.scalars(query)
    try:
        yield from chunks
    finally:
        chunks.close()


def find_file(
    db: Session,
    workspace_id: UUID,
    file_id: UUID,
    *,
    load_content: bool = False,
    lock: Literal["read", "write"] | None = None,
) -> WorkspaceFile | None:
    query = select(WorkspaceFile).where(
        WorkspaceFile.workspace_id == workspace_id,
        WorkspaceFile.id == file_id,
        WorkspaceFile.expires_at > datetime.now(UTC),
    )
    if load_content:
        query = query.options(undefer(WorkspaceFile.content))
    if lock:
        query = query.with_for_update(read=lock == "read")
    return db.scalar(query)


def purge_expired_files(db: Session, now: datetime) -> None:
    expired = (
        select(WorkspaceFile.id)
        .where(WorkspaceFile.expires_at <= now)
        .order_by(WorkspaceFile.expires_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    ids = list(db.scalars(expired))
    if ids:
        db.execute(
            delete(WorkspaceFileChunk).where(WorkspaceFileChunk.file_id.in_(ids))
        )
        db.execute(delete(WorkspaceFile).where(WorkspaceFile.id.in_(ids)))
