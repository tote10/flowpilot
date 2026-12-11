"""Configurable PDF composition, literal field extraction and structured rendering."""

from io import BytesIO
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID
from xml.sax.saxutils import escape

from PIL import Image, UnidentifiedImageError
from pydantic import Field
from pypdf import PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)
from reportlab.platypus.doctemplate import LayoutError

from backend.engine.executor import NodeError
from backend.integrations.pdf import pdf_reader, unicode_font
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import (
    Cell,
    FileOutput,
    ReadTable,
    open_bytes,
    write_artifact,
)
from backend.schemas.workflows import StrictModel


class PdfSource(ReadTable):
    pages: list[Annotated[int, Field(ge=1, le=100)]] | None = Field(
        default=None, min_length=1, max_length=100
    )


class PdfCompose(StrictModel):
    documents: list[PdfSource] = Field(min_length=1, max_length=8)
    filename: str = Field(min_length=1, max_length=120)


class LimitedPDF(BytesIO):
    def write(self, value: bytes) -> int:
        if self.tell() + len(value) > 8 * 1024**2:
            raise NodeError("Generated PDF exceeds the 8 MiB output limit")
        return super().write(value)


def compose(data: PdfCompose, context: ConnectorContext) -> FileOutput:
    writer = PdfWriter()
    try:
        for document in data.documents:
            with pdf_reader(document, context) as reader:
                selected = document.pages or list(range(1, len(reader.pages) + 1))
                if any(index > len(reader.pages) for index in selected):
                    raise NodeError("A selected PDF page does not exist")
                for index in selected:
                    if monotonic() >= context.deadline or len(writer.pages) >= 100:
                        raise NodeError(
                            "PDF composition exceeded its time or 100-page limit"
                        )
                    writer.add_page(
                        reader.pages[index - 1],
                        excluded_keys=(
                            "/Annots",
                            "/AA",
                            "/AF",
                            "/Metadata",
                            "/PieceInfo",
                        ),
                    )
        if not writer.pages:
            raise NodeError("Select at least one PDF page")
        with LimitedPDF() as result:
            writer.write(result)
            return write_artifact(
                result.getvalue(), "application/pdf", ".pdf", data.filename, context
            )
    except (PdfReadError, KeyError, ValueError, RecursionError, OSError):
        raise NodeError("A source document is not a supported PDF") from None


class FieldRule(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    after: str = Field(min_length=1, max_length=160)
    before: str | None = Field(default=None, min_length=1, max_length=160)
    required: bool = False


class FieldInput(StrictModel):
    pages: list[Annotated[str, Field(max_length=16000)]] = Field(
        min_length=1, max_length=100
    )
    fields: list[FieldRule] = Field(min_length=1, max_length=32)


class FieldOutput(StrictModel):
    values: dict[str, str | None]
    warnings: list[str]


def extract_fields(data: FieldInput, context: ConnectorContext) -> FieldOutput:
    values: dict[str, str | None] = {}
    warnings: list[str] = []
    if not any(page.strip() for page in data.pages):
        warnings.append(
            "The selected pages contain no text. OCR may be needed for scans."
        )
    for rule in data.fields:
        if monotonic() >= context.deadline:
            raise NodeError("Execution time limit exceeded")
        if rule.name in values:
            raise NodeError("Extraction field names must be unique")
        matches: set[str] = set()
        for page in data.pages:
            for line in page.splitlines():
                _, marker, tail = line.partition(rule.after)
                if marker:
                    candidate, end, _ = (
                        tail.partition(rule.before) if rule.before else (tail, "", "")
                    )
                    if (rule.before is None or end) and candidate.strip():
                        matches.add(candidate.strip())
                    if len(matches) > 1:
                        break
            if len(matches) > 1:
                break
        value = next(iter(matches)) if len(matches) == 1 else None
        if value is None:
            issue = f"{rule.name}: " + (
                "multiple different matches" if matches else "no matching text"
            )
            if rule.required:
                raise NodeError(issue)
            warnings.append(issue)
        if value is not None and len(value.encode()) > 4096:
            raise NodeError(f"{rule.name}: extracted value is longer than 4 KiB")
        values[rule.name] = value
    return FieldOutput(values=values, warnings=warnings)


class TextSection(StrictModel):
    kind: Literal["text"]
    text: str = Field(max_length=12000)
    heading: str | None = Field(default=None, max_length=160)
    show: bool = True


class TableSection(StrictModel):
    kind: Literal["table"]
    headers: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(
        min_length=1, max_length=12
    )
    rows: list[list[Cell]] = Field(max_length=500)
    show: bool = True


class StructuredPDF(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    sections: list[
        Annotated[TextSection | TableSection, Field(discriminator="kind")]
    ] = Field(min_length=1, max_length=40)
    filename: str = Field(min_length=1, max_length=120)
    page_size: Literal["A4", "Letter"] = "A4"
    orientation: Literal["portrait", "landscape"] = "portrait"
    margin: int = Field(default=42, ge=26, le=90)
    font_size: int = Field(default=10, ge=8, le=14)
    header: str = Field(default="", max_length=120)
    footer: str = Field(default="", max_length=120)
    page_numbers: bool = True
    logo_file_id: UUID | None = None


def render(data: StructuredPDF, context: ConnectorContext) -> FileOutput:
    font = unicode_font(context.pdf_font_path) if context.pdf_font_path else "Helvetica"
    page = A4 if data.page_size == "A4" else LETTER
    if data.orientation == "landscape":
        page = landscape(page)
    style = ParagraphStyle(
        "body", fontName=font, fontSize=data.font_size, leading=data.font_size + 4
    )
    title = ParagraphStyle(
        "title",
        parent=style,
        fontSize=data.font_size + 7,
        leading=data.font_size + 12,
        spaceAfter=12,
    )
    heading = ParagraphStyle(
        "heading",
        parent=style,
        fontSize=data.font_size + 2,
        leading=data.font_size + 6,
        spaceAfter=5,
    )
    glyphs = pdf_glyphs(font)
    header = checked_text(data.header, glyphs).replace("\n", " ")
    footer = checked_text(data.footer, glyphs).replace("\n", " ")

    def para(value: object, text_style: ParagraphStyle = style) -> Paragraph:
        return Paragraph(
            escape(checked_text(value, glyphs)).replace("\n", "<br/>"), text_style
        )

    story = [para(data.title, title)]
    for section in data.sections:
        if not section.show:
            continue
        if isinstance(section, TextSection):
            if section.heading:
                story.append(para(section.heading, heading))
            story.append(para(section.text))
        else:
            if any(len(row) != len(section.headers) for row in section.rows):
                raise NodeError("PDF table rows must match the configured headings")
            width = (page[0] - data.margin * 2 - 12) / len(section.headers)
            table = LongTable(
                [
                    [para(cell) for cell in row]
                    for row in [section.headers, *section.rows]
                ],
                colWidths=[width] * len(section.headers),
                repeatRows=1,
                splitByRow=1,
                splitInRow=1,
            )
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eeea")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        (
                            "LINEBELOW",
                            (0, 0),
                            (-1, -1),
                            0.25,
                            colors.HexColor("#cad4ce"),
                        ),
                    ]
                )
            )
            story.append(table)
        story.append(Spacer(1, 10))

    logo = load_logo(data.logo_file_id, context) if data.logo_file_id else None
    with LimitedPDF() as stream:
        doc = SimpleDocTemplate(
            stream,
            pagesize=page,
            title=data.title,
            leftMargin=data.margin,
            rightMargin=data.margin,
            topMargin=max(data.margin, 65 if logo else 43),
            bottomMargin=max(data.margin, 35),
            allowSplitting=True,
        )

        def decorate(canvas, document) -> None:
            if monotonic() >= context.deadline or document.page > 60:
                raise NodeError("PDF rendering exceeded its time or 60-page limit")
            canvas.setFont(font, data.font_size)
            if logo is not None:
                width, height = logo.getSize()
                ratio = min(75 / width, 27 / height)
                canvas.drawImage(
                    logo,
                    data.margin,
                    page[1] - 38,
                    width * ratio,
                    height * ratio,
                    mask="auto",
                )
            if header:
                canvas.drawRightString(page[0] - data.margin, page[1] - 28, header)
            if footer:
                canvas.drawString(data.margin, 19, footer)
            if data.page_numbers:
                canvas.drawRightString(
                    page[0] - data.margin, 19, f"Page {document.page}"
                )

        try:
            doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
        except LayoutError:
            raise NodeError(
                "A PDF section could not fit. Use fewer columns or a wider page."
            ) from None
        return write_artifact(
            stream.getvalue(), "application/pdf", ".pdf", data.filename, context
        )


def pdf_glyphs(font: str) -> set[int] | None:
    if font == "Helvetica":
        return None
    from reportlab.pdfbase import pdfmetrics

    return set(pdfmetrics.getFont(font).face.charWidths)


def checked_text(value: object, glyphs: set[int] | None) -> str:
    text = "" if value is None else str(value)
    if any(not char.isprintable() and char not in "\r\n\t" for char in text):
        raise NodeError("PDF text contains unsupported control characters")
    if glyphs is not None:
        if any(ord(char) not in glyphs for char in text if char not in "\r\n\t"):
            raise NodeError(
                "The installed PDF font is missing a character used in the document"
            )
    else:
        try:
            text.encode("cp1252")
        except UnicodeError:
            raise NodeError(
                "Configure a Unicode PDF font for the requested text"
            ) from None
    return text


def load_logo(identifier: UUID, context: ConnectorContext) -> ImageReader:
    with open_bytes(ReadTable(file_id=identifier), context) as stream:
        image = stream.read(512 * 1024 + 1)
    if len(image) > 512 * 1024:
        raise NodeError("PDF logos must be at most 512 KiB")
    try:
        with Image.open(BytesIO(image), formats=["PNG", "JPEG"]) as parsed:
            if parsed.width * parsed.height > 1_000_000:
                raise NodeError("PDF logos must have at most one million pixels")
            return ImageReader(parsed.convert("RGBA"))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise NodeError("Use a valid PNG or JPEG logo") from None


PDF_TOOLS = {
    "pdf.compose": Connector(PdfCompose, FileOutput, compose),
    "pdf.fields": Connector(FieldInput, FieldOutput, extract_fields),
    "pdf.render": Connector(StructuredPDF, FileOutput, render),
}
