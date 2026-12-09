from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from redis.exceptions import RedisError
from sqlalchemy import func, select

from backend.api.access import Database
from backend.core.security import digest
from backend.models.workflows import Execution

router = APIRouter(prefix="/operations", tags=["operations"])


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(
    request: Request,
    db: Database,
    authorization: Annotated[str | None, Header(max_length=512)] = None,
) -> str:
    settings = request.app.state.settings
    if settings.metrics_token is None:
        raise HTTPException(404, "Metrics are disabled")
    expected = f"Bearer {settings.metrics_token.get_secret_value()}"
    if authorization is None or not compare_digest(
        digest(expected), digest(authorization)
    ):
        raise HTTPException(401, "Metrics authorization required")
    try:
        heartbeat = int(
            bool(
                request.app.state.redis.get(
                    f"{settings.rate_limit_namespace}:dispatch-heartbeat"
                )
            )
        )
    except (RedisError, OSError):
        heartbeat = 0

    counts = dict(
        db.execute(
            select(Execution.status, func.count()).group_by(Execution.status)
        ).all()
    )
    lines = [
        "# TYPE flowpilot_dispatch_up gauge",
        f"flowpilot_dispatch_up {heartbeat}",
        "# TYPE flowpilot_executions gauge",
    ]
    for status in ("queued", "running", "succeeded", "failed", "cancelled"):
        lines.append(
            f'flowpilot_executions{{status="{status}"}} {counts.get(status, 0)}'
        )
    return "\n".join(lines) + "\n"
