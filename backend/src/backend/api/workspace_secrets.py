from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import load_only

from backend.api.access import Database, audit
from backend.api.workspaces import Admin, lock_workspace, mutate
from backend.core.security import credential_context, digest, encrypt, token
from backend.models.security import ApiKey, Credential
from backend.schemas.security import (
    CredentialInput,
    CredentialView,
    IssuedKey,
    KeyInput,
    KeyView,
)

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["workspace secrets"])


@router.get("/api-keys", response_model=list[KeyView])
def list_keys(access: Admin, db: Database) -> list[ApiKey]:
    return list(
        db.scalars(
            select(ApiKey)
            .where(ApiKey.workspace_id == access.workspace_id)
            .order_by(ApiKey.name, ApiKey.id)
        )
    )


@router.post(
    "/api-keys", response_model=IssuedKey, status_code=201, dependencies=mutate
)
def issue_key(
    data: KeyInput, access: Admin, db: Database, response: Response
) -> IssuedKey:
    access = lock_workspace(db, access)
    raw = f"fp_{token()}"
    key = ApiKey(
        workspace_id=access.workspace_id,
        user_id=access.principal.user_id,
        name=data.name,
        token_hash=digest(raw),
        scopes=sorted(set(data.scopes)),
        expires_at=datetime.now(UTC) + timedelta(days=data.expires_in_days),
    )
    db.add(key)
    db.flush()
    audit(db, "api_key.created", access.principal, access.workspace_id, key.id)
    result = IssuedKey(
        id=key.id,
        name=key.name,
        scopes=key.scopes,
        expires_at=key.expires_at,
        token=raw,
    )
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.delete("/api-keys/{key_id}", status_code=204, dependencies=mutate)
def revoke_key(key_id: UUID, access: Admin, db: Database) -> None:
    access = lock_workspace(db, access)
    key = db.scalar(
        select(ApiKey).where(
            ApiKey.id == key_id, ApiKey.workspace_id == access.workspace_id
        )
    )
    if key is None:
        raise HTTPException(404, "API key not found")
    db.delete(key)
    audit(db, "api_key.revoked", access.principal, access.workspace_id, key.id)
    db.commit()


@router.get("/credentials", response_model=list[CredentialView])
def list_credentials(
    access: Admin,
    db: Database,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    kind: Annotated[str | None, Query(max_length=64)] = None,
) -> list[Credential]:
    query = (
        select(Credential)
        .options(
            load_only(
                Credential.id, Credential.name, Credential.kind, Credential.updated_at
            )
        )
        .where(Credential.workspace_id == access.workspace_id)
    )
    if kind is not None:
        query = query.where(Credential.kind == kind)
    return list(
        db.scalars(
            query.order_by(Credential.name, Credential.id).offset(offset).limit(limit)
        )
    )


@router.post(
    "/credentials", response_model=CredentialView, status_code=201, dependencies=mutate
)
def create_credential(
    data: CredentialInput, access: Admin, db: Database, request: Request
) -> Credential:
    access = lock_workspace(db, access)
    key = request.app.state.settings.credential_key_bytes
    if key is None:
        raise HTTPException(503, "Configure the installation credential encryption key")
    credential_id = uuid4()
    associated = credential_context(access.workspace_id, credential_id, data.kind)
    credential = Credential(
        id=credential_id,
        workspace_id=access.workspace_id,
        kind=data.kind,
        name=data.name,
        ciphertext=encrypt(data.secret.get_secret_value().encode(), key, associated),
        updated_at=datetime.now(UTC),
    )
    db.add(credential)
    audit(
        db, "credential.created", access.principal, access.workspace_id, credential.id
    )
    db.commit()
    return credential


@router.delete("/credentials/{credential_id}", status_code=204, dependencies=mutate)
def remove_credential(credential_id: UUID, access: Admin, db: Database) -> None:
    access = lock_workspace(db, access)
    credential = db.scalar(
        select(Credential).where(
            Credential.id == credential_id,
            Credential.workspace_id == access.workspace_id,
        )
    )
    if credential is None:
        raise HTTPException(404, "Credential not found")
    db.delete(credential)
    audit(
        db, "credential.deleted", access.principal, access.workspace_id, credential.id
    )
    db.commit()
