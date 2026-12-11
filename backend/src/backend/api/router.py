import logging

from fastapi import APIRouter, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.api import (
    auth,
    connectors,
    dashboard,
    events,
    files,
    operations,
    templates,
    workflows,
    workspace_secrets,
    workspaces,
)

router = APIRouter(prefix="/api/v1")
for resource in (
    auth,
    workspaces,
    workspace_secrets,
    dashboard,
    workflows,
    connectors,
    events,
    files,
    operations,
    templates,
):
    router.include_router(resource.router)
logger = logging.getLogger(__name__)


@router.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", responses={503: {"description": "Dependency unavailable"}})
def readiness(request: Request, response: Response) -> dict[str, str | dict[str, str]]:
    checks = {"postgres": "ok", "redis": "ok"}
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        checks["postgres"] = "unavailable"
        logger.warning("readiness_postgres_unavailable")

    try:
        if not request.app.state.redis.ping():
            checks["redis"] = "unavailable"
    except (RedisError, OSError):
        checks["redis"] = "unavailable"
    if checks["redis"] == "unavailable":
        logger.warning("readiness_redis_unavailable")

    ready = all(status == "ok" for status in checks.values())
    if not ready:
        response.status_code = 503
    return {"status": "ready" if ready else "unavailable", "checks": checks}
