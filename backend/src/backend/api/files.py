from asyncio import timeout
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import PurePath
from sqlite3 import Error as ScratchError
from tempfile import SpooledTemporaryFile
from time import monotonic
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import ConfigDict, Field
from sqlalchemy import delete, select
from starlette.concurrency import run_in_threadpool

from backend.api.access import (
    Access,
    Database,
    Principal,
    WorkspaceHeader,
    audit,
    authenticate,
    throttle,
    workspace_access,
)
from backend.engine.executor import NodeError
from backend.integrations.data_pipeline import (
    CombineInput,
    CombineOptions,
    Operation,
    PipelineInput,
    combine_tables,
    pipeline,
)
from backend.integrations.sdk import ConnectorContext
from backend.integrations.studio import StudioPlan, preview_plan
from backend.integrations.studio_source import StudioSource, profile
from backend.integrations.tabular import (
    MAX_BASE64,
    Cell,
    ReadRows,
    ReadTable,
    ReadWorkbook,
    Table,
    csv_read,
    decode,
    excel_read,
    excel_sheets,
    json_read,
)
from backend.models.files import WorkspaceFile, WorkspaceFileChunk
from backend.schemas.workflows import StrictModel
from backend.services.connectors import open_workspace_file
from backend.services.files import (
    FILE_CHUNK_BYTES,
    FILE_LIMIT,
    file_chunks,
    find_file,
    store_file,
    store_upload,
    validate_filename,
)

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
def list_files(
    db: Database,
    access: Read,
    limit: Annotated[int, Query(ge=1, le=128)] = FILE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkspaceFile]:
    return list(
        db.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.workspace_id == access.workspace_id,
                WorkspaceFile.expires_at > datetime.now(UTC),
            )
            .order_by(WorkspaceFile.created_at.desc(), WorkspaceFile.id)
            .limit(limit)
            .offset(offset)
        )
    )


@router.post("", response_model=FileView, status_code=201)
def upload_file(
    upload: Upload, db: Database, access: Write, request: Request
) -> FileView:
    try:
        item = store_file(
            db,
            access.workspace_id,
            upload.filename,
            decode(upload.content),
            request.app.state.settings,
        )
    except NodeError as exc:
        raise HTTPException(422, str(exc)) from None
    audit(db, "file.uploaded", access.principal, access.workspace_id, item.id)
    view = FileView.model_validate(item)
    db.commit()
    return view


@router.get("/limits")
def file_limits(request: Request, _access: Read) -> dict[str, int]:
    settings = request.app.state.settings
    return {
        "max_bytes": settings.file_max_bytes,
        "workspace_bytes": settings.file_workspace_bytes,
        "workspace_files": FILE_LIMIT,
        "retention_days": settings.file_retention_days,
    }


@router.post(
    "/raw",
    response_model=FileView,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                },
            },
        }
    },
)
async def upload_binary(
    request: Request,
    db: Database,
    access: Write,
    filename: Annotated[str, Query(min_length=1, max_length=120)],
) -> FileView:
    settings = request.app.state.settings
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Use application/octet-stream for binary uploads")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise HTTPException(415, "Compressed request bodies are unsupported")
    try:
        media_type = validate_filename(filename)
    except NodeError as exc:
        raise HTTPException(422, str(exc)) from None
    length = request.headers.get("content-length")
    if length is not None and (
        not length.isascii() or not length.isdecimal() or len(length) > 10
    ):
        raise HTTPException(400, "Invalid Content-Length")
    if length is not None and int(length) > settings.file_max_bytes:
        raise HTTPException(413, "File exceeds the installation upload limit")
    await run_in_threadpool(db.commit)
    try:
        async with timeout(60), request.app.state.file_upload_slots:
            return await receive_upload(request, db, access, filename, media_type)
    except TimeoutError:
        raise HTTPException(408, "File upload timed out") from None


async def receive_upload(
    request: Request,
    db: Database,
    access: Access,
    filename: str,
    media_type: str,
) -> FileView:
    settings = request.app.state.settings
    size = 0
    with SpooledTemporaryFile(max_size=FILE_CHUNK_BYTES) as stream:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.file_max_bytes:
                raise HTTPException(413, "File exceeds the installation upload limit")
            await run_in_threadpool(stream.write, chunk)

        def persist() -> FileView:
            stream.seek(0)
            prefix = stream.read(8)
            stream.seek(0)
            signatures = {
                "application/pdf": b"%PDF-",
                "image/png": b"\x89PNG\r\n\x1a\n",
                "image/jpeg": b"\xff\xd8\xff",
            }
            signature = (
                b"PK\x03\x04"
                if filename.lower().endswith(".xlsx")
                else signatures.get(media_type)
            )
            if signature is not None and not prefix.startswith(signature):
                raise HTTPException(422, "File signature does not match its extension")
            try:
                item = store_upload(
                    db, access.workspace_id, filename, size, stream, settings
                )
            except NodeError as exc:
                raise HTTPException(422, str(exc)) from None
            audit(db, "file.uploaded", access.principal, access.workspace_id, item.id)
            result = FileView.model_validate(item)
            db.commit()
            return result

        return await run_in_threadpool(persist)


@router.get("/{file_id}/metadata", response_model=FileView)
def file_metadata(file_id: UUID, db: Database, access: Read) -> WorkspaceFile:
    item = find_file(db, access.workspace_id, file_id)
    if item is None:
        raise HTTPException(404, "File not found")
    return item


@router.get("/{file_id}", response_class=Response)
def download_file(file_id: UUID, db: Database, access: Read) -> Response:
    item = find_file(db, access.workspace_id, file_id, lock="read")
    if item is None:
        raise HTTPException(404, "File not found")

    def stream() -> Iterator[bytes]:
        yield from file_chunks(db, item)

    return StreamingResponse(
        stream(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Length": str(item.size),
        },
    )


@router.delete("/{file_id}", status_code=204)
def delete_file(file_id: UUID, db: Database, access: Write) -> Response:
    item = find_file(db, access.workspace_id, file_id, lock="write")
    if item is None:
        raise HTTPException(404, "File not found")
    db.execute(delete(WorkspaceFileChunk).where(WorkspaceFileChunk.file_id == item.id))
    db.delete(item)
    audit(db, "file.deleted", access.principal, access.workspace_id, file_id)
    db.commit()
    return Response(status_code=204)


def studio_context(request: Request, db: Database, access: Read) -> ConnectorContext:
    throttle(request, "studio-inspection", str(access.principal.user_id), 60, 60)
    settings = request.app.state.settings
    return ConnectorContext(
        deadline=monotonic() + 20,
        open_file=lambda identifier: open_workspace_file(
            db, access.workspace_id, identifier
        ),
        studio_max_columns=settings.studio_max_columns,
        studio_scratch_bytes=settings.studio_scratch_bytes,
        studio_export_bytes=settings.studio_export_bytes,
        studio_record_bytes=settings.studio_record_bytes,
    )


@router.get("/studio/worksheets/{file_id}")
def studio_worksheets(
    file_id: UUID, request: Request, db: Database, access: Read
) -> dict:
    if find_file(db, access.workspace_id, file_id) is None:
        raise HTTPException(404, "File is missing or expired")
    try:
        return excel_sheets(
            ReadTable(file_id=file_id), studio_context(request, db, access)
        ).model_dump()
    except NodeError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/studio/profile")
def studio_profile(
    config: StudioSource, request: Request, db: Database, access: Read
) -> dict:
    try:
        return profile(config, studio_context(request, db, access))
    except NodeError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/studio/preview")
def studio_preview(
    config: StudioPlan, request: Request, db: Database, access: Read
) -> dict:
    try:
        return preview_plan(config, studio_context(request, db, access))
    except (ScratchError, OSError):
        raise HTTPException(
            422,
            "The sample reached its processing limit. Use an advanced range or simplify the join.",
        ) from None
    except NodeError as error:
        raise HTTPException(422, str(error)) from None


class PreviewConfig(StrictModel):
    header: bool = True
    offset: int = Field(default=0, ge=0, le=100_000)
    other_offset: int = Field(default=0, ge=0, le=100_000)
    other_file_id: UUID | None = None
    other_sheet: str | None = Field(default=None, max_length=31)
    combine: CombineOptions | None = None
    sheet: str | None = Field(default=None, max_length=31)
    limit: int = Field(default=100, ge=1, le=999)
    operations: list[Operation] = Field(default_factory=list, max_length=24)


def preview_source(
    file: WorkspaceFile,
    context: ConnectorContext,
    limit: int,
    header: bool,
    sheet: str | None,
    offset: int,
) -> tuple[Table, list[str], bool]:
    suffix = PurePath(file.filename).suffix.lower()
    has_header = header or suffix == ".json"
    source = ReadRows(
        file_id=file.id, limit=limit + 1, offset=offset, header=has_header
    )
    sheets = []
    if suffix == ".xlsx":
        sheets = excel_sheets(source, context).sheets
        table = excel_read(ReadWorkbook(**source.model_dump(), sheet=sheet), context)
    elif suffix == ".csv":
        table = csv_read(source, context)
    elif suffix == ".json":
        table = json_read(source, context)
    else:
        raise NodeError("Choose a CSV, XLSX or JSON file")
    size = limit + int(has_header)
    return Table(rows=table.rows[:size]), sheets, len(table.rows) > size


@router.post("/{file_id}/preview")
def preview_table(
    file_id: UUID, config: PreviewConfig, request: Request, db: Database, access: Read
) -> dict:
    throttle(request, "table-preview", str(access.principal.user_id), 30, 60)
    item = find_file(db, access.workspace_id, file_id)
    if item is None:
        raise HTTPException(404, "File is missing or expired")
    suffix = PurePath(item.filename).suffix.lower()
    context = ConnectorContext(
        deadline=monotonic() + 8,
        open_file=lambda identifier: open_workspace_file(
            db, access.workspace_id, identifier
        ),
        studio_max_columns=request.app.state.settings.studio_max_columns,
        studio_scratch_bytes=request.app.state.settings.studio_scratch_bytes,
        studio_export_bytes=request.app.state.settings.studio_export_bytes,
        studio_record_bytes=request.app.state.settings.studio_record_bytes,
    )
    header = config.header or suffix == ".json"
    try:
        table, sheets, limited = preview_source(
            item, context, config.limit, header, config.sheet, config.offset
        )
        if not table.rows:
            raise NodeError("The file has no records or column headings to inspect")
        if config.other_file_id:
            if not header or config.combine is None:
                raise NodeError(
                    "Combining files requires column headings and a matching mode"
                )
            other = find_file(db, access.workspace_id, config.other_file_id)
            if other is None:
                raise HTTPException(404, "Second file is missing or expired")
            right, _, right_limited = preview_source(
                other,
                context,
                config.limit,
                True,
                config.other_sheet,
                config.other_offset,
            )
            limited |= right_limited
            table = combine_tables(
                CombineInput(
                    rows=table.rows, right=right.rows, **config.combine.model_dump()
                ),
                context,
            )
        result = pipeline(
            PipelineInput(rows=table.rows, operations=config.operations, header=header),
            context,
        )
    except (NodeError, ValueError) as failure:
        raise HTTPException(422, str(failure)) from None

    input_rows = (
        table.rows
        if header
        else [
            [f"Column {index + 1}" for index in range(len(table.rows[0]))],
            *table.rows,
        ]
    )

    def sample(rows: list[list[Cell]]) -> list[list[Cell]]:
        return [
            [
                f"{value[:240]}…"
                if isinstance(value, str) and len(value) > 240
                else value
                for value in row
            ]
            for row in rows[1:11]
        ]

    return {
        "sheets": sheets,
        "window_limited": limited,
        "input_columns": input_rows[0],
        "columns": result.columns,
        "input_rows": sample(input_rows),
        "output_rows": sample(result.rows),
        "input_count": result.input_count,
        "output_count": result.output_count,
    }
