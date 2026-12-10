from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, undefer

from backend.engine.executor import NodeError
from backend.integrations.tabular import MAX_BYTES
from backend.models.files import WorkspaceFile
from backend.models.security import Workspace

FILE_LIMIT = 128
FILE_RETENTION = timedelta(days=7)
MEDIA_TYPES = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".eml": "message/rfc822",
}


def store_file(
    db: Session, workspace_id: UUID, filename: str, content: bytes
) -> WorkspaceFile:
    media_type = MEDIA_TYPES.get(PurePath(filename).suffix.lower())
    if (
        media_type is None
        or not 1 <= len(filename) <= 120
        or filename != filename.strip()
        or any(
            not character.isprintable() or character in "/\\" for character in filename
        )
    ):
        raise NodeError("Use a filename ending in .csv, .xlsx, .pdf or .eml")
    if not 0 < len(content) <= MAX_BYTES:
        raise NodeError("File must contain between 1 byte and 128 KiB")
    db.get(Workspace, workspace_id, with_for_update=True)
    count = db.scalar(
        select(func.count())
        .select_from(WorkspaceFile)
        .where(WorkspaceFile.workspace_id == workspace_id)
    )
    if count is not None and count >= FILE_LIMIT:
        raise NodeError("Workspace file quota reached")
    now = datetime.now(UTC)
    item = WorkspaceFile(
        workspace_id=workspace_id,
        filename=filename,
        media_type=media_type,
        size=len(content),
        content=content,
        created_at=now,
        expires_at=now + FILE_RETENTION,
    )
    db.add(item)
    db.flush()
    return item


def find_file(
    db: Session, workspace_id: UUID, file_id: UUID, *, load_content: bool = False
) -> WorkspaceFile | None:
    query = select(WorkspaceFile).where(
        WorkspaceFile.workspace_id == workspace_id,
        WorkspaceFile.id == file_id,
        WorkspaceFile.expires_at > datetime.now(UTC),
    )
    if load_content:
        query = query.options(undefer(WorkspaceFile.content))
    return db.scalar(query)


def purge_expired_files(db: Session, now: datetime) -> None:
    expired = (
        select(WorkspaceFile.id)
        .where(WorkspaceFile.expires_at <= now)
        .order_by(WorkspaceFile.expires_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(WorkspaceFile).where(WorkspaceFile.id.in_(expired)))
