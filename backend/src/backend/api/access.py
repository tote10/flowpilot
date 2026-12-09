from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.security import digest, expired
from backend.db.session import get_session
from backend.models.security import ApiKey, AuditEvent, LoginSession, Membership, User
from backend.schemas.security import Scope

COOKIE = "flowpilot_session"
LEVEL = {"viewer": 0, "editor": 1, "admin": 2, "owner": 3}
Database = Annotated[Session, Depends(get_session)]
WorkspaceHeader = Annotated[UUID, Header(alias="X-Workspace-Id")]
COOKIE_SECURITY = {"type": "apiKey", "in": "cookie", "name": COOKIE}
RATE_LIMIT = """
local n = redis.call('incr', KEYS[1])
if n == 1 then redis.call('expire', KEYS[1], ARGV[1]) end
return n
"""


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    key: ApiKey | None = None


@dataclass(frozen=True)
class Access:
    principal: Principal
    workspace_id: UUID
    role: str


def csrf(request: Request) -> None:
    origin = request.headers.get("origin")
    settings = request.app.state.settings
    if request.headers.get("x-flowpilot-csrf") != "1" or (
        origin is not None and origin not in settings.cors_origins
    ):
        raise HTTPException(403, "Browser request verification failed")


def throttle(
    request: Request, bucket: str, identifier: str, limit: int, seconds: int
) -> None:
    namespace = request.app.state.settings.rate_limit_namespace
    key = f"{namespace}:rate:{bucket}:{digest(identifier)}"
    try:
        count = request.app.state.redis.eval(RATE_LIMIT, 1, key, seconds)
    except (RedisError, OSError):
        raise HTTPException(503, "Request protection unavailable") from None
    if count > limit:
        raise HTTPException(
            429, "Too many requests", headers={"Retry-After": str(seconds)}
        )


def throttle_ip(request: Request, bucket: str, limit: int, seconds: int) -> None:
    throttle(
        request,
        bucket,
        request.client.host if request.client else "unknown",
        limit,
        seconds,
    )


def current_user(request: Request, session: Database) -> User | None:
    value = request.cookies.get(COOKIE)
    if value is None or len(value) != 43:
        return None
    login = session.get(LoginSession, digest(value))
    if login is None or expired(login.expires_at):
        return None
    return session.get(User, login.user_id)


def require_user(request: Request, session: Database) -> User:
    user = current_user(request, session)
    if user is None:
        raise HTTPException(401, "Authentication required")
    return user


SignedIn = Annotated[User, Depends(require_user)]


def authenticate(request: Request, session: Database) -> Principal:
    header = request.headers.get("authorization")
    if header is not None:
        kind, _, value = header.partition(" ")
        if kind.lower() != "bearer" or not value.startswith("fp_") or len(value) != 46:
            raise HTTPException(401, "Invalid API key")
        key = session.scalar(select(ApiKey).where(ApiKey.token_hash == digest(value)))
        if key is None or expired(key.expires_at):
            raise HTTPException(401, "Invalid API key")
        throttle(request, "workflow-api-key", str(key.id), 600, 60)
        return Principal(key.user_id, key)

    user = require_user(request, session)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf(request)
        throttle(request, "workflow-mutation", str(user.id), 120, 60)
    return Principal(user.id)


def workspace_access(
    session: Session,
    principal: Principal,
    workspace_id: UUID,
    minimum: str = "viewer",
    scope: Scope | None = None,
) -> Access:
    key = principal.key
    if key is not None and key.workspace_id != workspace_id:
        raise HTTPException(404, "Workspace not found")
    member = session.get(Membership, (workspace_id, principal.user_id))
    if member is None:
        raise HTTPException(404, "Workspace not found")
    if LEVEL[member.role] < LEVEL[minimum] or (
        key is not None and scope not in key.scopes
    ):
        raise HTTPException(403, "Insufficient permissions")
    return Access(principal, workspace_id, member.role)


def workflow_read(
    workspace_id: WorkspaceHeader,
    session: Database,
    principal: Annotated[Principal, Depends(authenticate)],
) -> Access:
    return workspace_access(session, principal, workspace_id, scope="workflows:read")


def workflow_write(
    workspace_id: WorkspaceHeader,
    session: Database,
    principal: Annotated[Principal, Depends(authenticate)],
) -> Access:
    return workspace_access(
        session, principal, workspace_id, "editor", "workflows:write"
    )


def workflow_run(
    workspace_id: WorkspaceHeader,
    session: Database,
    principal: Annotated[Principal, Depends(authenticate)],
) -> Access:
    return workspace_access(session, principal, workspace_id, "editor", "workflows:run")


def audit(
    session: Session,
    action: str,
    actor: Principal | None = None,
    workspace_id: UUID | None = None,
    resource_id: UUID | None = None,
) -> None:
    session.add(
        AuditEvent(
            action=action,
            user_id=actor.user_id if actor else None,
            api_key_id=actor.key.id if actor and actor.key else None,
            workspace_id=workspace_id,
            resource_id=resource_id,
            created_at=datetime.now(UTC),
        )
    )
