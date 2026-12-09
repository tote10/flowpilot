from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from backend.api.access import SignedIn
from backend.integrations.registry import CONNECTORS

router = APIRouter(tags=["integrations"])


class ConnectorView(BaseModel):
    key: str
    credential_kind: str | None
    config_schema: dict[str, Any]
    output_schema: dict[str, Any]


@router.get("/connectors", response_model=list[ConnectorView])
def list_connectors(_user: SignedIn) -> list[ConnectorView]:
    return [
        ConnectorView(
            key=key,
            credential_kind=connector.credential_kind,
            config_schema=connector.config.model_json_schema(),
            output_schema=connector.output.model_json_schema(),
        )
        for key, connector in sorted(CONNECTORS.items())
    ]
