from base64 import b64encode
from io import BytesIO
from time import monotonic
from uuid import uuid4

import pytest
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext, StoredArtifact


def document(*pages):
    buffer = BytesIO()
    pdf = Canvas(buffer)
    for text in pages:
        pdf.drawString(50, 400, text)
        pdf.showPage()
    pdf.save()
    return b64encode(buffer.getvalue()).decode()


@pytest.fixture
def storage():
    outputs = []

    def save(name, data):
        outputs.append(data)
        return StoredArtifact(
            file_id=uuid4(), filename=name, size=len(data), media_type="application/pdf"
        )

    return ConnectorContext(deadline=monotonic() + 10, save_file=save), outputs


def test_compose_pdf_uses_ordered_pages_and_multiple_documents(storage):
    context, output = storage
    CONNECTORS["pdf.compose"].invoke(
        {
            "filename": "pages.pdf",
            "documents": [
                {"content": document("First", "Second"), "pages": [2]},
                {"content": document("Third")},
            ],
        },
        context,
    )
    reader = PdfReader(BytesIO(output[0]))
    assert [page.extract_text().strip() for page in reader.pages] == ["Second", "Third"]


def test_fields_report_absent_and_ambiguous_values(storage):
    context, _ = storage
    result = CONNECTORS["pdf.fields"].invoke(
        {
            "pages": ["Badge: X2 | hall\nArea: A", "Area: B"],
            "fields": [
                {"name": "code", "after": "Badge:", "before": "|", "required": True},
                {"name": "section", "after": "Area:"},
                {"name": "missing", "after": "Other:"},
            ],
        },
        context,
    )
    assert result["values"] == {"code": "X2", "section": None, "missing": None}
    assert len(result["warnings"]) == 2
    with pytest.raises(NodeError, match="multiple different matches"):
        CONNECTORS["pdf.fields"].invoke(
            {
                "pages": ["Item: A", "Item: B"],
                "fields": [{"name": "result", "after": "Item:", "required": True}],
            },
            context,
        )


def test_structured_render_includes_table_and_repeated_page_elements(storage):
    context, output = storage
    CONNECTORS["pdf.render"].invoke(
        {
            "title": "Résumé & status",
            "filename": "summary.pdf",
            "orientation": "landscape",
            "header": "Workspace report",
            "footer": "Internal review",
            "sections": [
                {"kind": "text", "text": "Text with <literal brackets>"},
                {"kind": "text", "text": "Excluded", "show": False},
                {
                    "kind": "table",
                    "headers": ["Device", "Total"],
                    "rows": [[f"Entry {i}", i] for i in range(170)],
                },
            ],
        },
        context,
    )
    pages = PdfReader(BytesIO(output[0])).pages
    assert len(pages) > 1
    assert pages[0].mediabox.width > pages[0].mediabox.height
    text = "".join(page.extract_text() for page in pages)
    assert "Résumé & status" in text
    assert "<literal brackets>" in text
    assert "Excluded" not in text
    assert text.count("Workspace report") == len(pages)
    assert text.count("Device") == len(pages)


def test_text_tables_flag_non_table_lines(storage):
    context, _ = storage
    encoded = document("Header line", "Alpha|4|Queued", "Beta|5|Ready")
    # The source has one line per page. Only the selected rows match.
    result = CONNECTORS["pdf.text_tables"].invoke(
        {"content": encoded, "columns": 3, "separator": "pipe"}, context
    )
    assert result["tables"][0]["skipped_lines"] == 1
    assert result["tables"][1]["rows"] == [["Alpha", "4", "Queued"]]
    assert result["tables"][2]["rows"] == [["Beta", "5", "Ready"]]
    assert any("no rows" in message for message in result["warnings"])
