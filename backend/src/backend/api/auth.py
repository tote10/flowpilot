from datetime import UTC, datetime, timedelta
from secrets import compare_digest
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from backend.api.access import (
    COOKIE,
    Database,
    Principal,
    SignedIn,
    audit,
    csrf,
    current_user,
    throttle,
    throttle_ip,
)
from backend.core.security import digest, expired, password_hash, token, verify_password
from backend.models.security import (
    INITIAL_WORKSPACE_ID,
    Invitation,
    LoginSession,
    Membership,
    PasswordReset,
    User,
    Workspace,
)
from backend.schemas.security import (
    AcceptInvitation,
    Account,
    AccountInput,
    EmailInput,
    LoginInput,
    ResetInput,
)
from backend.services.reset_mail import send_reset

router = APIRouter(prefix="/auth", tags=["authentication"])
browser_mutation = [Depends(csrf)]
password_slots = BoundedSemaphore(2)
session_docs = {"security": [{"FlowPilotSession": []}]}


def hash_password(
    value: str, *, verify: bool = False, stored: str | None = None
) -> str | bool:
    if not password_slots.acquire(blocking=False):
        raise HTTPException(
            429, "Password service is busy", headers={"Retry-After": "1"}
        )
    try:
        return verify_password(value, stored) if verify else password_hash(value)
    finally:
        password_slots.release()


def new_session(request: Request, response: Response, db: Database, user: User) -> None:
    settings = request.app.state.settings
    previous = request.cookies.get(COOKIE)
    if previous and len(previous) == 43:
        db.execute(
            delete(LoginSession).where(LoginSession.token_hash == digest(previous))
        )
    raw_token = token()
    lifetime = timedelta(hours=settings.session_hours)
    db.add(
        LoginSession(
            token_hash=digest(raw_token),
            user_id=user.id,
            expires_at=datetime.now(UTC) + lifetime,
        )
    )
    response.set_cookie(
        COOKIE,
        raw_token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path="/api/v1",
    )
    response.headers["Cache-Control"] = "no-store"


def make_user(email: str, password: str) -> User:
    hashed = hash_password(password)
    assert isinstance(hashed, str)
    return User(email=email, password_hash=hashed)


@router.post("/bootstrap", response_model=Account, dependencies=browser_mutation)
def bootstrap(
    data: AccountInput,
    request: Request,
    response: Response,
    db: Database,
    supplied_token: Annotated[
        str | None, Header(alias="X-Bootstrap-Token", max_length=256)
    ] = None,
) -> User:
    throttle_ip(request, "bootstrap", 8, 60)
    configured = request.app.state.settings.bootstrap_token
    if (
        configured is None
        or supplied_token is None
        or not compare_digest(
            digest(configured.get_secret_value()), digest(supplied_token)
        )
    ):
        raise HTTPException(403, "Bootstrap token is invalid or bootstrap is disabled")
    workspace = db.get(Workspace, INITIAL_WORKSPACE_ID, with_for_update=True)
    if workspace is None:
        raise HTTPException(503, "Apply the FlowPilot database migrations")
    if db.scalar(
        select(Membership.user_id)
        .where(Membership.workspace_id == workspace.id)
        .limit(1)
    ):
        raise HTTPException(409, "Installation already initialized")
    user = make_user(data.email, data.password.get_secret_value())
    db.add(user)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    new_session(request, response, db, user)
    audit(db, "installation.bootstrapped", Principal(user.id), workspace.id)
    db.commit()
    return user


@router.post("/login", response_model=Account, dependencies=browser_mutation)
def login(data: LoginInput, request: Request, response: Response, db: Database) -> User:
    throttle_ip(request, "login-ip", 30, 60)
    throttle(request, "login-account", data.email, 12, 60)
    user = db.scalar(select(User).where(User.email == data.email))
    stored = user.password_hash if user else None
    if (
        not hash_password(data.password.get_secret_value(), verify=True, stored=stored)
        or user is None
    ):
        raise HTTPException(401, "Incorrect email or password")
    locked_user = db.get(User, user.id, with_for_update=True, populate_existing=True)
    if locked_user is None or locked_user.password_hash != stored:
        raise HTTPException(401, "Incorrect email or password")
    new_session(request, response, db, locked_user)
    audit(db, "session.created", Principal(locked_user.id))
    db.commit()
    return locked_user


@router.get("/me", response_model=Account, openapi_extra=session_docs)
def me(user: SignedIn, response: Response) -> User:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post(
    "/logout",
    status_code=204,
    dependencies=browser_mutation,
    openapi_extra=session_docs,
)
def logout(request: Request, response: Response, db: Database, user: SignedIn) -> None:
    value = request.cookies[COOKIE]
    db.execute(delete(LoginSession).where(LoginSession.token_hash == digest(value)))
    audit(db, "session.revoked", Principal(user.id))
    db.commit()
    response.delete_cookie(
        COOKIE,
        path="/api/v1",
        httponly=True,
        secure=request.app.state.settings.session_cookie_secure,
        samesite="lax",
    )


@router.post("/password-reset/request", status_code=202, dependencies=browser_mutation)
def request_reset(
    data: EmailInput, request: Request, tasks: BackgroundTasks, db: Database
) -> None:
    throttle_ip(request, "reset-ip", 15, 60)
    throttle(request, "reset-account", data.email, 5, 3600)
    settings = request.app.state.settings
    user = db.scalar(select(User).where(User.email == data.email).with_for_update())
    if (
        user is not None
        and settings.smtp_host
        and settings.smtp_sender
        and settings.reset_frontend_origin
    ):
        raw_token = token()
        db.add(
            PasswordReset(
                token_hash=digest(raw_token),
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )
        db.commit()
        tasks.add_task(send_reset, settings, data.email, raw_token)


@router.post("/password-reset/confirm", status_code=204, dependencies=browser_mutation)
def confirm_reset(data: ResetInput, request: Request, db: Database) -> None:
    throttle_ip(request, "reset-confirm", 12, 60)
    token_hash = digest(data.token.get_secret_value())
    reset = db.get(PasswordReset, token_hash)
    if reset is None or expired(reset.expires_at):
        raise HTTPException(400, "Invalid or expired reset token")
    user = db.get(User, reset.user_id, with_for_update=True, populate_existing=True)
    reset = db.get(PasswordReset, token_hash, populate_existing=True)
    if user is None or reset is None or expired(reset.expires_at):
        raise HTTPException(400, "Invalid or expired reset token")
    hashed = hash_password(data.password.get_secret_value())
    assert isinstance(hashed, str)
    user.password_hash = hashed
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    audit(db, "password.reset", Principal(user.id))
    db.commit()


@router.post(
    "/invitations/accept", response_model=Account, dependencies=browser_mutation
)
def accept_invitation(
    data: AcceptInvitation,
    request: Request,
    response: Response,
    db: Database,
) -> User:
    throttle_ip(request, "invite-accept", 15, 60)
    lookup = select(Invitation).where(
        Invitation.token_hash == digest(data.token.get_secret_value())
    )
    invitation = db.scalar(lookup)
    if invitation is None:
        raise HTTPException(400, "Invalid or expired invitation")
    db.get(Workspace, invitation.workspace_id, with_for_update=True)
    invitation = db.scalar(lookup.execution_options(populate_existing=True))
    if (
        invitation is None
        or invitation.accepted_at is not None
        or expired(invitation.expires_at)
    ):
        raise HTTPException(400, "Invalid or expired invitation")
    issuer = db.get(Membership, (invitation.workspace_id, invitation.invited_by))
    if (
        issuer is None
        or issuer.role not in {"owner", "admin"}
        or (invitation.role == "admin" and issuer.role != "owner")
    ):
        raise HTTPException(400, "Invalid or expired invitation")

    user = current_user(request, db)
    existing = db.scalar(select(User).where(User.email == invitation.email))
    if user is not None and user.email != invitation.email:
        raise HTTPException(403, "Sign in with the invited email address")
    if existing is not None and user is None:
        raise HTTPException(401, "Sign in with the invited email address")
    if user is None:
        if data.password is None:
            raise HTTPException(422, "A password is required for the invited account")
        user = make_user(invitation.email, data.password.get_secret_value())
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            raise HTTPException(409, "Sign in with the invited email address") from None
    if db.get(Membership, (invitation.workspace_id, user.id)) is None:
        db.add(
            Membership(
                workspace_id=invitation.workspace_id,
                user_id=user.id,
                role=invitation.role,
            )
        )
    invitation.accepted_at = datetime.now(UTC)
    new_session(request, response, db, user)
    audit(
        db,
        "invitation.accepted",
        Principal(user.id),
        invitation.workspace_id,
        invitation.id,
    )
    db.commit()
    return user
