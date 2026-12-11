import re
from decimal import Decimal
from unicodedata import normalize

from pydantic import Field

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.schemas.workflows import StrictModel

REFERENCE = re.compile(
    r"^[ \t]*invoice[ \t]*(?:number|no\.?|id|#)[ \t]*[:#]?[ \t]*([A-Za-z0-9][A-Za-z0-9_/-]{0,63})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
AMOUNT = r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,3}|[0-9]{1,12})(?:\.[0-9]{1,2})?"
TOTAL = re.compile(
    rf"^[ \t]*(?i:grand[ \t]+total|total|amount[ \t]+due)[ \t]*:[ \t]*(?:([A-Z]{{3}})[ \t]+({AMOUNT})|({AMOUNT})[ \t]+([A-Z]{{3}}))[ \t]*$",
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
    text = normalize("NFKC", "\n".join(data.pages)).replace("\r\n", "\n")
    references = set(REFERENCE.findall(text))
    totals = {
        (
            Decimal((leading_amount or trailing_amount).replace(",", "")),
            leading_currency or trailing_currency,
        )
        for leading_currency, leading_amount, trailing_amount, trailing_currency in TOTAL.findall(
            text
        )
    }
    if len(references) != 1 or len(totals) != 1:
        issue = (
            "missing invoice number"
            if not references
            else "conflicting invoice numbers"
            if len(references) > 1
            else "missing currency-qualified total"
            if not totals
            else "conflicting totals"
        )
        raise NodeError(
            f"Invoice requires one explicit invoice number and total: {issue}"
        )
    amount, currency = next(iter(totals))
    return InvoiceFields(
        reference=next(iter(references)), amount=f"{amount:.2f}", currency=currency
    )


INVOICES = {"invoice.read": Connector(InvoicePages, InvoiceFields, read_invoice)}
