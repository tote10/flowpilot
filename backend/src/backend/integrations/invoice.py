import re

from pydantic import Field

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.schemas.workflows import StrictModel

REFERENCE = re.compile(
    r"^[ \t]*invoice[ \t]+(?:number|no\.?|id)[ \t]*:[ \t]*([A-Za-z0-9][A-Za-z0-9_/-]{0,63})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
TOTAL = re.compile(
    r"^[ \t]*(?i:(?:grand[ \t]+)?total)[ \t]*:[ \t]*([0-9]{1,12}(?:\.[0-9]{2})?)[ \t]+([A-Z]{3})[ \t]*$",
    re.MULTILINE,
)


class InvoicePages(StrictModel):
    pages: list[str] = Field(min_length=1, max_length=20)


class InvoiceFields(StrictModel):
    reference: str
    amount: str
    currency: str


def read_invoice(data: InvoicePages, _context: ConnectorContext) -> InvoiceFields:
    if sum(map(len, data.pages)) > 24_000:
        raise NodeError("Invoice text exceeds its processing limit")
    text = "\n".join(data.pages).replace("\r\n", "\n")
    references = set(REFERENCE.findall(text))
    totals = set(TOTAL.findall(text))
    if len(references) != 1 or len(totals) != 1:
        raise NodeError("Invoice requires one explicit invoice number and total")
    amount, currency = next(iter(totals))
    return InvoiceFields(
        reference=next(iter(references)), amount=amount, currency=currency
    )


INVOICES = {"invoice.read": Connector(InvoicePages, InvoiceFields, read_invoice)}
