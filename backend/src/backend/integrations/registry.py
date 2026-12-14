from typing import Any

from backend.integrations.data_pipeline import DATA_PIPELINE
from backend.integrations.invoice import INVOICES
from backend.integrations.mail_files import MAIL_FILES
from backend.integrations.messaging import MESSAGING
from backend.integrations.pdf import PDF
from backend.integrations.pdf_tools import PDF_TOOLS
from backend.integrations.provider_apis import PROVIDER_APIS
from backend.integrations.sdk import Connector
from backend.integrations.sql import SQL
from backend.integrations.studio import STUDIO
from backend.integrations.table_ops import TABLE_OPS
from backend.integrations.tabular import TABULAR

CONNECTORS: dict[str, Connector[Any, Any]] = {
    **TABULAR,
    **TABLE_OPS,
    **DATA_PIPELINE,
    **STUDIO,
    **MESSAGING,
    **MAIL_FILES,
    **PDF,
    **PDF_TOOLS,
    **INVOICES,
    **SQL,
    **PROVIDER_APIS,
}
