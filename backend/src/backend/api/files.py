from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import ConfigDict, Field
from sqlalchemy import select

from backend.api.access import (
    Access,
    Database,
    Principal,
    WorkspaceHeader,
    audit,
    authenticate,
    workspace_access,
)
from backend.engine.executor import NodeError
from backend.integrations.tabular import MAX_BASE64, decode
from backend.models.files import WorkspaceFile
from backend.schemas.workflows import StrictModel
from backend.services.files import FILE_LIMIT, find_file, store_file

router = APIRouter(prefix="/files", tags=["files"])
Authenticated = Annotated[Principal, Depends(authenticate)]


def file_read(
    workspace: WorkspaceHeader, db: Database, principal: Authenticated
) -> Access:
    return workspace_access(db, principal, workspace, scope="files:read")


def file_write(
    workspace: WorkspaceHeader, db: Database, principal: Authenticated
) -> Access:
    return workspace_access(db, principal, workspace, "editor", "files:write")


Read = Annotated[Access, Depends(file_read)]
Write = Annotated[Access, Depends(file_write)]


class Upload(StrictModel):
    filename: str = Field(min_length=1, max_length=120)
    content: str = Field(max_length=MAX_BASE64)


class FileView(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    media_type: str
    size: int
    created_at: datetime
    expires_at: datetime


@router.get("", response_model=list[FileView])
def list_files(db: Database, access: Read) -> list[WorkspaceFile]:
    return list(
        db.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.workspace_id == access.workspace_id,
                WorkspaceFile.expires_at > datetime.now(UTC),
            )
            .order_by(WorkspaceFile.created_at.desc(), WorkspaceFile.id)
            .limit(FILE_LIMIT)
        )
    )


@router.post("", response_model=FileView, status_code=201)
def upload_file(upload: Upload, db: Database, access: Write) -> FileView:
    try:
        item = store_file(
            db, access.workspace_id, upload.filename, decode(upload.content)
        )
    except NodeError as exc:
        raise HTTPException(422, str(exc)) from None
    audit(db, "file.uploaded", access.principal, access.workspace_id, item.id)
    view = FileView.model_validate(item)
    db.commit()
    return view


@router.get("/{file_id}", response_class=Response)
def download_file(file_id: UUID, db: Database, access: Read) -> Response:
    item = find_file(db, access.workspace_id, file_id, load_content=True)
    if item is None:
        raise HTTPException(404, "File not found")
    return Response(
        item.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{file_id}", status_code=204)
def delete_file(file_id: UUID, db: Database, access: Write) -> Response:
    item = find_file(db, access.workspace_id, file_id)
    if item is None:
        raise HTTPException(404, "File not found")
    db.delete(item)
    audit(db, "file.deleted", access.principal, access.workspace_id, file_id)
    db.commit()
    return Response(status_code=204)
