from asyncio import sleep
from collections.abc import AsyncIterator
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from backend.api.access import Database, authenticate, throttle, workspace_access
from backend.api.workflows import Read, find_execution
from backend.schemas.workflows import ExecutionRead

router = APIRouter(tags=["execution events"])


@router.get(
    "/executions/{execution_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
def execution_events(
    execution_id: UUID, request: Request, db: Database, access: Read
) -> StreamingResponse:
    workspace_id = access.workspace_id
    execution = find_execution(execution_id, db, workspace_id)
    throttle(request, "execution-stream", str(access.principal.user_id), 30, 60)
    initial = ExecutionRead.model_validate(execution)
    db.rollback()

    def refresh() -> ExecutionRead:
        with request.app.state.session_factory() as session:
            principal = authenticate(request, session)
            workspace_access(session, principal, workspace_id, scope="workflows:read")
            return ExecutionRead.model_validate(
                find_execution(execution_id, session, workspace_id)
            )

    async def send_events() -> AsyncIterator[str]:
        end = monotonic() + 25
        snapshot = initial
        previous = None
        while True:
            revision = (snapshot.status, len(snapshot.steps))
            if previous != revision:
                yield f"event: execution\ndata: {snapshot.model_dump_json()}\n\n"
                previous = revision
            if snapshot.status in {"succeeded", "failed", "cancelled"}:
                return
            if monotonic() >= end:
                yield "event: reconnect\ndata: {}\n\n"
                return
            await sleep(2)
            try:
                snapshot = await run_in_threadpool(refresh)
            except HTTPException:
                yield "event: stream-closed\ndata: {}\n\n"
                return
            yield ": heartbeat\n\n"

    return StreamingResponse(
        send_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
