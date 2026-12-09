from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, select

from backend.api.access import (
    Access,
    Database,
    Principal,
    SignedIn,
    audit,
    csrf,
    workspace_access,
)
from backend.core.security import digest, token
from backend.models.security import (
    ApiKey,
    AuditEvent,
    Invitation,
    Membership,
    User,
    Workspace,
)
from backend.schemas.security import (
    AuditView,
    InvitationInput,
    InvitationView,
    MemberChange,
    MemberView,
    WorkspaceInput,
    WorkspaceView,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
mutate = [Depends(csrf)]


def admin_access(workspace_id: UUID, user: SignedIn, db: Database) -> Access:
    return workspace_access(db, Principal(user.id), workspace_id, "admin")


Admin = Annotated[Access, Depends(admin_access)]


def lock_workspace(db: Database, access: Access) -> Access:
    db.get(Workspace, access.workspace_id, with_for_update=True)
    return workspace_access(db, access.principal, access.workspace_id, "admin")


@router.get("", response_model=list[WorkspaceView])
def list_workspaces(user: SignedIn, db: Database) -> list[WorkspaceView]:
    return [
        WorkspaceView(id=workspace.id, name=workspace.name, role=role)
        for workspace, role in db.execute(
            select(Workspace, Membership.role)
            .join(Membership)
            .where(Membership.user_id == user.id)
            .order_by(Workspace.name, Workspace.id)
        )
    ]


@router.post("", response_model=WorkspaceView, status_code=201, dependencies=mutate)
def create_workspace(
    data: WorkspaceInput, user: SignedIn, db: Database
) -> WorkspaceView:
    workspace = Workspace(name=data.name)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    audit(db, "workspace.created", Principal(user.id), workspace.id, workspace.id)
    result = WorkspaceView(id=workspace.id, name=workspace.name, role="owner")
    db.commit()
    return result


@router.get("/{workspace_id}/members", response_model=list[MemberView])
def members(workspace_id: UUID, user: SignedIn, db: Database) -> list[MemberView]:
    workspace_access(db, Principal(user.id), workspace_id)
    return [
        MemberView(id=member.id, email=member.email, role=role)
        for member, role in db.execute(
            select(User, Membership.role)
            .join(Membership)
            .where(Membership.workspace_id == workspace_id)
            .order_by(User.email)
        )
    ]


def editable_member(db: Database, access: Access, user_id: UUID) -> Membership:
    member = db.get(Membership, (access.workspace_id, user_id))
    if member is None:
        raise HTTPException(404, "Workspace member not found")
    if member.role == "owner" or (member.role == "admin" and access.role != "owner"):
        raise HTTPException(403, "Insufficient permissions to modify this member")
    return member


@router.patch(
    "/{workspace_id}/members/{user_id}", response_model=MemberView, dependencies=mutate
)
def change_member(
    user_id: UUID, data: MemberChange, access: Admin, db: Database
) -> MemberView:
    access = lock_workspace(db, access)
    member = editable_member(db, access, user_id)
    if data.role == "admin" and access.role != "owner":
        raise HTTPException(403, "Only the owner can grant the administrator role")
    member.role = data.role
    user = db.get(User, user_id)
    assert user is not None
    result = MemberView(id=user.id, email=user.email, role=data.role)
    audit(db, "membership.changed", access.principal, access.workspace_id, user_id)
    db.commit()
    return result


@router.delete(
    "/{workspace_id}/members/{user_id}", status_code=204, dependencies=mutate
)
def remove_member(user_id: UUID, access: Admin, db: Database) -> None:
    access = lock_workspace(db, access)
    db.delete(editable_member(db, access, user_id))
    db.execute(
        delete(ApiKey).where(
            ApiKey.workspace_id == access.workspace_id,
            ApiKey.user_id == user_id,
        )
    )
    audit(db, "membership.removed", access.principal, access.workspace_id, user_id)
    db.commit()


@router.post(
    "/{workspace_id}/invitations",
    response_model=InvitationView,
    status_code=201,
    dependencies=mutate,
)
def invite(
    data: InvitationInput, access: Admin, db: Database, response: Response
) -> InvitationView:
    access = lock_workspace(db, access)
    if data.role == "admin" and access.role != "owner":
        raise HTTPException(403, "Only the owner can invite an administrator")
    existing = db.scalar(select(User).where(User.email == data.email))
    if (
        existing is not None
        and db.get(Membership, (access.workspace_id, existing.id)) is not None
    ):
        raise HTTPException(409, "Account is already a workspace member")
    raw_token = token()
    invitation = Invitation(
        workspace_id=access.workspace_id,
        invited_by=access.principal.user_id,
        email=data.email,
        role=data.role,
        token_hash=digest(raw_token),
        expires_at=datetime.now(UTC) + timedelta(days=3),
    )
    db.add(invitation)
    db.flush()
    result = InvitationView(
        id=invitation.id, token=raw_token, expires_at=invitation.expires_at
    )
    audit(
        db, "invitation.created", access.principal, access.workspace_id, invitation.id
    )
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/{workspace_id}/audit", response_model=list[AuditView])
def audit_log(
    db: Database,
    access: Admin,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditEvent]:
    return list(
        db.scalars(
            select(AuditEvent)
            .where(AuditEvent.workspace_id == access.workspace_id)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
            .limit(limit)
            .offset(offset)
        )
    )


@router.delete(
    "/{workspace_id}/invitations/{invitation_id}", status_code=204, dependencies=mutate
)
def revoke_invitation(invitation_id: UUID, admin: Admin, db: Database) -> None:
    access = lock_workspace(db, admin)
    invitation = db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.workspace_id == access.workspace_id,
            Invitation.accepted_at.is_(None),
        )
    )
    if invitation is None:
        raise HTTPException(404, "Active invitation not found")
    if invitation.role == "admin" and access.role != "owner":
        raise HTTPException(
            403, "Only the owner can revoke an administrator invitation"
        )
    db.delete(invitation)
    audit(
        db, "invitation.revoked", access.principal, access.workspace_id, invitation_id
    )
    db.commit()
