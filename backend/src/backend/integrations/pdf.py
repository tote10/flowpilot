from base64 import b64encode
from io import BytesIO
from textwrap import wrap
from time import monotonic
from typing import Annotated

from pydantic import Field
from pypdf import PdfReader, apply_configuration
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import (
    FileOutput,
    ReadTable,
    read_bytes,
    write_artifact,
)
from backend.schemas.workflows import HttpConfig, StrictModel


class Document(StrictModel):
    title: str = Field(min_length=1, max_length=80, pattern=r"^[\x20-\x7E]+$")
    text: str = Field(max_length=12000, pattern=r"^[\x09\x0A\x0D\x20-\x7E]*$")
    filename: str | None = Field(default=None, min_length=1, max_length=120)
    page_numbers: bool = False


class ReadDocument(ReadTable):
    pages: list[Annotated[int, Field(ge=1, le=20)]] | None = Field(
        default=None, min_length=1, max_length=20
    )
    require_text: bool = False


class Pages(StrictModel):
    pages: list[str]


class Scan(ReadTable):
    pages: list[Annotated[int, Field(ge=1, le=20)]] = Field(
        default_factory=lambda: [1], min_length=1, max_length=3
    )


def ocr(data: Scan, context: ConnectorContext) -> Pages:
    if context.ocr_endpoint is None or context.http is None:
        raise NodeError("Installation OCR service is not configured")
    if len(set(data.pages)) != len(data.pages):
        raise NodeError("Requested OCR pages must be unique")
    value = read_bytes(data, context)
    if not value.startswith(b"%PDF-"):
        raise NodeError("OCR input must be a PDF")
    url = context.ocr_endpoint
    response = context.http(
        HttpConfig(url=url, method="POST"),
        {"content": b64encode(value).decode("ascii"), "pages": data.pages},
        url,
    )
    body = response.get("body") if isinstance(response, dict) else None
    pages = body.get("pages") if isinstance(body, dict) else None
    if (
        not isinstance(pages, list)
        or len(pages) != len(data.pages)
        or any(not isinstance(page, str) or len(page) > 16000 for page in pages)
    ):
        raise NodeError("OCR service returned invalid page text")
    return Pages(pages=pages)


def generate(data: Document, context: ConnectorContext) -> FileOutput:
    stream = BytesIO()
    canvas = Canvas(stream, pagesize=A4, pageCompression=1)
    canvas.setTitle(data.title)
    lines = [data.title, ""]
    for paragraph in data.text.splitlines():
        lines.extend(wrap(paragraph, 85) or [""])
    for offset in range(0, len(lines), 55):
        if monotonic() >= context.deadline:
            raise NodeError("Execution time limit exceeded")
        canvas.setFont("Courier", 10)
        for index, line in enumerate(lines[offset : offset + 55]):
            canvas.drawString(42, 800 - index * 13, line)
        if data.page_numbers:
            canvas.drawRightString(A4[0] - 42, 42, f"Page {offset // 55 + 1}")
        canvas.showPage()
    canvas.save()
    return write_artifact(
        stream.getvalue(), "application/pdf", ".pdf", data.filename, context
    )


def extract(data: ReadDocument, context: ConnectorContext) -> Pages:
    pages = []
    size = 0
    try:
        with apply_configuration(
            maximum_declared_stream_length=2_000_000,
            array_based_stream_maximum_output_length=2_000_000,
            zlib_maximum_output_length=2_000_000,
            lzw_maximum_output_length=2_000_000,
            run_length_maximum_output_length=2_000_000,
            jbig2_maximum_output_length=2_000_000,
            brotli_maximum_output_length=2_000_000,
            stream_decoding_work_maximum_length=4_000_000,
            stream_parsing_work_maximum_count=100_000,
            page_tree_maximum_entries=400,
            page_tree_maximum_page_entries=1800,
        ):
            reader = PdfReader(
                BytesIO(read_bytes(data, context)),
                strict=True,
                xref_stream_maximum_entries=3000,
            )
            if reader.is_encrypted or len(reader.pages) > 20:
                raise NodeError(
                    "Encrypted documents and PDFs over 20 pages are unsupported"
                )
            selected = (
                data.pages
                if data.pages is not None
                else range(1, len(reader.pages) + 1)
            )
            if len(set(selected)) != len(selected) or any(
                number > len(reader.pages) for number in selected
            ):
                raise NodeError("Requested PDF pages must be unique and exist")
            for number in selected:
                if monotonic() >= context.deadline:
                    raise NodeError("Execution time limit exceeded")
                text = reader.pages[number - 1].extract_text()
                size += len(text.encode())
                if size > 128 * 1024:
                    raise NodeError("Extracted PDF text exceeds 128 KiB")
                pages.append(text)
    except (PdfReadError, ValueError, RecursionError, KeyError, OSError):
        raise NodeError("File is not a supported PDF") from None
    if data.require_text and not any(page.strip() for page in pages):
        raise NodeError("Selected PDF pages contain no extractable text")
    return Pages(pages=pages)


PDF = {
    "pdf.generate": Connector(Document, FileOutput, generate),
    "pdf.extract": Connector(ReadDocument, Pages, extract),
    "pdf.ocr": Connector(Scan, Pages, ocr),
}
