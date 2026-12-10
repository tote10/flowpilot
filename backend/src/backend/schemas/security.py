from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, SecretStr, StringConstraints

from backend.schemas.workflows import StrictModel

Role = Literal["owner", "admin", "editor", "viewer"]
AssignableRole = Literal["admin", "editor", "viewer"]
Scope = Literal[
    "workflows:read", "workflows:write", "workflows:run", "files:read", "files:write"
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$",
    ),
]
Password = Annotated[SecretStr, Field(min_length=12, max_length=256)]
Token = Annotated[SecretStr, Field(min_length=32, max_length=128)]


class EmailInput(StrictModel):
    email: Email


class AccountInput(EmailInput):
    password: Password


class LoginInput(EmailInput):
    password: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class Account(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str


class ResetInput(StrictModel):
    token: Token
    password: Password


class AcceptInvitation(StrictModel):
    token: Token
    password: Password | None = None


class WorkspaceInput(StrictModel):
    name: Name


class WorkspaceView(WorkspaceInput):
    id: UUID
    role: Role


class MemberChange(StrictModel):
    role: AssignableRole


class MemberView(Account):
    role: Role


class InvitationInput(EmailInput):
    role: AssignableRole


class InvitationView(StrictModel):
    id: UUID
    token: str
    expires_at: datetime


class KeyInput(StrictModel):
    name: Name
    scopes: list[Scope] = Field(min_length=1, max_length=5)
    expires_in_days: int = Field(default=30, ge=1, le=365)


class KeyView(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    scopes: list[Scope]
    expires_at: datetime


class IssuedKey(KeyView):
    token: str


class CredentialInput(StrictModel):
    name: Name
    kind: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    secret: Annotated[SecretStr, Field(min_length=1, max_length=16384)]


class CredentialView(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    kind: str
    updated_at: datetime


class AuditView(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None
    api_key_id: UUID | None
    action: str
    resource_id: UUID | None
    created_at: datetime
