import logging
from datetime import UTC, datetime
from uuid import UUID

from celery import Celery
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from sqlalchemy.orm import sessionmaker

from backend.core.config import Settings
from backend.core.logging import configure_logging
from backend.core.redis import create_redis_client
from backend.db.session import create_database_engine
from backend.schemas.workflows import MAX_WORKFLOW_SECONDS
from backend.services.executions import (
    collect_pending,
    run_execution,
)

logger = logging.getLogger(__name__)


def create_celery_app(settings: Settings | None = None) -> Celery:
    settings = settings if settings is not None else Settings()
    configure_logging(settings.log_level)
    app = Celery("flowpilot", broker=settings.redis_url, backend=settings.redis_url)
    session_factory = sessionmaker(bind=create_database_engine(settings))
    app.conf.update(
        accept_content=["json"],
        task_serializer="json",
        result_serializer="json",
        broker_connection_timeout=settings.dependency_timeout_seconds,
        broker_transport_options={
            "socket_connect_timeout": settings.dependency_timeout_seconds,
            "socket_timeout": settings.dependency_timeout_seconds,
        },
        redis_socket_connect_timeout=settings.dependency_timeout_seconds,
        redis_socket_timeout=settings.dependency_timeout_seconds,
        result_expires=300,
        beat_schedule={
            "flowpilot-dispatch": {
                "task": "flowpilot.dispatch",
                "schedule": 5.0,
                "options": {"expires": 5},
            }
        },
    )

    @app.task(name="flowpilot.diagnostic", shared=False)
    def diagnostic() -> str:
        return "ok"

    @app.task(
        name="flowpilot.execute",
        shared=False,
        ignore_result=True,
        time_limit=MAX_WORKFLOW_SECONDS + 10,
    )
    def execute_workflow(execution_id: str) -> None:
        with session_factory() as session:
            run_execution(
                session,
                UUID(execution_id),
                settings.http_allowed_origins,
                tuple(settings.http_private_origins),
                settings=settings,
            )

    @app.task(name="flowpilot.dispatch", shared=False, ignore_result=True)
    def dispatch_workflows() -> None:
        with session_factory() as session:
            pending = collect_pending(
                session, datetime.now(UTC), settings.execution_retention_days
            )
        try:
            with create_redis_client(settings) as redis:
                redis.set(
                    f"{settings.rate_limit_namespace}:dispatch-heartbeat", "1", ex=30
                )
        except (RedisError, OSError):
            logger.warning("dispatch_heartbeat_unavailable")
        for execution_id in pending:
            try:
                execute_workflow.apply_async(args=[str(execution_id)], retry=False)
            except OperationalError:
                logger.warning("execution_dispatch_unavailable")
                break

    return app
