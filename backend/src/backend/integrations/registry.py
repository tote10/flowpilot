from typing import Any

from backend.integrations.messaging import MESSAGING
from backend.integrations.pdf import PDF
from backend.integrations.provider_apis import PROVIDER_APIS
from backend.integrations.sdk import Connector
from backend.integrations.sql import SQL
from backend.integrations.tabular import TABULAR

CONNECTORS: dict[str, Connector[Any, Any]] = {
    **TABULAR,
    **MESSAGING,
    **PDF,
    **SQL,
    **PROVIDER_APIS,
}
