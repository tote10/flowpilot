from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from textwrap import wrap
from time import monotonic
from typing import Annotated

from pydantic import Field, model_validator
from pypdf import PdfReader, apply_configuration
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.pdfgen.canvas import Canvas

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import (
    FileOutput,
    ReadTable,
    open_bytes,
    read_bytes,
    write_artifact,
)
from backend.schemas.workflows import HttpConfig, StrictModel


class Document(StrictModel):
    title: str = Field(min_length=1, max_length=80)
    text: str = Field(max_length=12000)
    filename: str | None = Field(default=None, min_length=1, max_length=120)
    page_numbers: bool = False


class ReadDocument(ReadTable):
    pages: list[Annotated[int, Field(ge=1, le=100)]] | None = Field(
        default=None, min_length=1, max_length=100
    )
    require_text: bool = False


class Pages(StrictModel):
    pages: list[str]


class Scan(ReadTable):
    pages: list[Annotated[int, Field(ge=1, le=20)]] = Field(
        default_factory=lambda: [1], min_length=1, max_length=3
    )

    @model_validator(mode="before")
    @classmethod
    def legacy_english_option(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("languages") == ["eng"]:
            return {key: value for key, value in data.items() if key != "languages"}
        return data


def ocr(data: Scan, context: ConnectorContext) -> Pages:
    if context.ocr_endpoint is None or context.http is None:
        raise NodeError("Installation OCR service is not configured")
    if len(set(data.pages)) != len(data.pages):
        raise NodeError("Requested OCR pages must be unique")
    url = context.ocr_endpoint
    if context.binary_http is not None:
        from urllib.parse import urlencode

        query = urlencode(
            {
                "pages": ",".join(map(str, data.pages)),
            }
        )
        with open_bytes(data, context) as stream:
            if not stream.read(5) == b"%PDF-":
                raise NodeError("OCR input must be a PDF")
            if stream.seek(0, 2) > 10 * 1024**2:
                raise NodeError("OCR accepts PDFs up to 10 MiB")
            stream.seek(0)
            response = context.binary_http(f"{url}?{query}", stream)
    else:
        value = read_bytes(data, context)
        if not value.startswith(b"%PDF-"):
            raise NodeError("OCR input must be a PDF")
        payload = {"content": b64encode(value).decode("ascii"), "pages": data.pages}
        response = context.http(HttpConfig(url=url, method="POST"), payload, url)
    body = response.get("body") if isinstance(response, dict) else None
    pages = body.get("pages") if isinstance(body, dict) else None
    if (
        not isinstance(pages, list)
        or len(pages) != len(data.pages)
        or any(not isinstance(page, str) or len(page) > 16000 for page in pages)
    ):
        raise NodeError("OCR service returned invalid page text")
    return Pages(pages=pages)


@lru_cache(maxsize=8)
def unicode_font(path: str) -> str:
    name = "FlowPilot-" + sha256(path.encode()).hexdigest()[:12]
    try:
        pdfmetrics.registerFont(TTFont(name, path))
    except (OSError, TTFError):
        raise NodeError("The configured PDF Unicode font could not be loaded") from None
    return name


def generate(data: Document, context: ConnectorContext) -> FileOutput:
    if not data.title.isprintable() or any(
        not char.isprintable() and char not in "\t\r\n" for char in data.text
    ):
        raise NodeError("PDF text contains unsupported control characters")
    font = "Courier"
    if not (data.title + data.text).isascii():
        if not context.pdf_font_path:
            raise NodeError(
                "Configure PDF_FONT_PATH to generate documents with non-ASCII text"
            )
        font = unicode_font(context.pdf_font_path)
        supported = pdfmetrics.getFont(font).face.charWidths
        if any(
            ord(char) not in supported
            for char in data.title + data.text
            if char not in "\t\r\n"
        ):
            raise NodeError(
                "The installed PDF font does not cover some requested characters"
            )
    stream = BytesIO()
    canvas = Canvas(stream, pagesize=A4, pageCompression=1)
    canvas.setTitle(data.title)
    lines = [data.title, ""]
    for paragraph in data.text.splitlines():
        lines.extend(wrap(paragraph, 85) or [""])
    for offset in range(0, len(lines), 55):
        if monotonic() >= context.deadline:
            raise NodeError("Execution time limit exceeded")
        canvas.setFont(font, 10)
        for index, line in enumerate(lines[offset : offset + 55]):
            canvas.drawString(42, 800 - index * 13, line)
        if data.page_numbers:
            canvas.drawRightString(A4[0] - 42, 42, f"Page {offset // 55 + 1}")
        canvas.showPage()
    canvas.save()
    return write_artifact(
        stream.getvalue(), "application/pdf", ".pdf", data.filename, context
    )


@contextmanager
def pdf_reader(data: ReadTable, context: ConnectorContext) -> Iterator[PdfReader]:
    with (
        open_bytes(data, context) as source,
        apply_configuration(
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
        ),
    ):
        reader = PdfReader(
            source,
            strict=True,
            xref_stream_maximum_entries=12000,
        )
        if reader.is_encrypted or len(reader.pages) > 100:
            raise NodeError(
                "Encrypted documents and PDFs over 100 pages are unsupported"
            )
        yield reader


def extract(data: ReadDocument, context: ConnectorContext) -> Pages:
    pages = []
    size = 0
    try:
        with pdf_reader(data, context) as reader:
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
