import logging
from asyncio import Semaphore
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from backend.api.access import COOKIE_SECURITY
from backend.api.body_limit import BodyLimit
from backend.api.router import router
from backend.core.config import Settings
from backend.core.logging import configure_logging
from backend.core.redis import create_redis_client
from backend.db.session import create_database_engine

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        async with AsyncExitStack() as stack:
            engine = create_database_engine(settings)
            stack.push_async_callback(run_in_threadpool, engine.dispose)
            redis_client = create_redis_client(settings)
            stack.push_async_callback(run_in_threadpool, redis_client.close)
            app.state.engine = engine
            app.state.file_upload_slots = Semaphore(settings.file_upload_concurrency)
            app.state.session_factory = sessionmaker(bind=engine)
            app.state.redis = redis_client
            logger.info("application_started")
            try:
                yield
            finally:
                logger.info("application_stopping")

    app = FastAPI(title="FlowPilot", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(BodyLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_credentials=True,
        allow_headers=[
            "Accept",
            "Content-Type",
            "Authorization",
            "X-Webhook-Token",
            "X-Workspace-Id",
            "X-FlowPilot-CSRF",
            "X-Bootstrap-Token",
            "Idempotency-Key",
            "X-Webhook-Timestamp",
            "X-Webhook-Delivery",
            "X-Webhook-Signature",
        ],
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {key: error[key] for key in ("loc", "msg", "type")}
                    for error in exc.errors()
                ]
            },
        )

    app.include_router(router)

    def openapi() -> dict:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=app.title, version=app.version, routes=app.routes
            )
            schema.setdefault("components", {})["securitySchemes"] = {
                "FlowPilotSession": COOKIE_SECURITY,
                "FlowPilotApiKey": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "FlowPilot API key",
                },
                "WebhookToken": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-Webhook-Token",
                },
                "WebhookSignature": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-Webhook-Signature",
                },
            }
            for path, methods in schema["paths"].items():
                resource = path.removeprefix("/api/v1/").split("/")[0]
                if resource in {
                    "workflows",
                    "executions",
                    "workspaces",
                    "files",
                    "connectors",
                    "schedules",
                    "templates",
                    "webhooks",
                }:
                    security = [{"FlowPilotSession": []}]
                    if resource in {"workflows", "executions", "files", "schedules"}:
                        security.append({"FlowPilotApiKey": []})
                    elif resource == "webhooks":
                        security = [{"WebhookToken": []}, {"WebhookSignature": []}]
                    for method, operation in methods.items():
                        if method in {"get", "post", "put", "patch", "delete"}:
                            operation["security"] = security
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi

    @app.get("/")
    def root() -> dict[str, str]:
        return {"name": "FlowPilot"}

    return app
