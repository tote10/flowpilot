from io import BytesIO
from textwrap import wrap
from time import monotonic

from pydantic import Field
from pypdf import PdfReader, apply_configuration
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import Artifact, ReadTable, artifact, decode
from backend.schemas.workflows import StrictModel


class Document(StrictModel):
    title: str = Field(min_length=1, max_length=80, pattern=r"^[\x20-\x7E]+$")
    text: str = Field(max_length=12000, pattern=r"^[\x09\x0A\x0D\x20-\x7E]*$")


class Pages(StrictModel):
    pages: list[str]


def generate(data: Document, context: ConnectorContext) -> Artifact:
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
        canvas.showPage()
    canvas.save()
    return artifact(stream.getvalue(), "application/pdf")


def extract(data: ReadTable, context: ConnectorContext) -> Pages:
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
                BytesIO(decode(data.content)),
                strict=True,
                xref_stream_maximum_entries=3000,
            )
            if reader.is_encrypted or len(reader.pages) > 20:
                raise NodeError(
                    "Encrypted documents and PDFs over 20 pages are unsupported"
                )
            for page in reader.pages:
                if monotonic() >= context.deadline:
                    raise NodeError("Execution time limit exceeded")
                text = page.extract_text()
                size += len(text.encode())
                if size > 128 * 1024:
                    raise NodeError("Extracted PDF text exceeds 128 KiB")
                pages.append(text)
    except (PdfReadError, ValueError, RecursionError, KeyError, OSError):
        raise NodeError("File is not a supported PDF") from None
    return Pages(pages=pages)


PDF = {
    "pdf.generate": Connector(Document, Artifact, generate),
    "pdf.extract": Connector(ReadTable, Pages, extract),
}
