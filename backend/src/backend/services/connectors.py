from collections.abc import Callable
from uuid import UUID

from cryptography.exceptions import InvalidTag
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.security import decrypt
from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext
from backend.models.security import Credential
from backend.schemas.workflows import HttpConfig, IntegrationConfig


def get_credential(
    db: Session,
    workspace_id: UUID,
    config: IntegrationConfig,
    kind: str | None,
) -> Credential | None:
    if kind is None:
        if config.credential_id is not None:
            raise NodeError("This connector does not accept credentials")
        return None
    credential = db.scalar(
        select(Credential).where(
            Credential.id == config.credential_id,
            Credential.workspace_id == workspace_id,
            Credential.kind == kind,
        )
    )
    if credential is None:
        raise NodeError("Connector credential is missing or has the wrong kind")
    return credential


def run_connector(
    config: IntegrationConfig,
    params: dict[str, JsonValue],
    *,
    db: Session,
    workspace_id: UUID,
    key: bytes | None,
    deadline: float,
    http: Callable[[HttpConfig, JsonValue, str], JsonValue],
    smtp_host: str | None,
    smtp_port: int,
    postgres: tuple[str, int, bool] | None,
    mysql: tuple[str, int, bool] | None,
    authorized_http: Callable[[HttpConfig, JsonValue, str, str | None], JsonValue],
) -> JsonValue:
    connector = CONNECTORS.get(config.connector)
    if connector is None:
        raise NodeError("Unknown connector")
    credential = get_credential(db, workspace_id, config, connector.credential_kind)
    secret = None
    if credential is not None:
        if key is None:
            raise NodeError("Credential encryption key is unavailable")
        associated = f"{workspace_id}:{credential.id}:{credential.kind}".encode()
        try:
            secret = decrypt(credential.ciphertext, key, associated).decode()
        except (InvalidTag, UnicodeDecodeError):
            raise NodeError("Credential could not be opened") from None
    db.commit()
    return connector.invoke(
        params,
        ConnectorContext(
            deadline,
            secret,
            http,
            smtp_host,
            smtp_port,
            postgres,
            mysql,
            authorized_http,
        ),
    )
