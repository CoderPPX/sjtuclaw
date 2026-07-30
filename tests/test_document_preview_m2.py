"""M2 document parsing + paged preview tests (plan §3, §5, §6 test 7-11)."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment  # noqa: E402
from agent.documents.DocumentConfig import ParseConfig  # noqa: E402
from agent.documents.DocumentParser import DocumentParseError, DocumentParser  # noqa: E402
from agent.documents.DocumentPreviewService import (  # noqa: E402
    DocumentPreviewLocatorError,
    DocumentPreviewService,
    DocumentPreviewUnsupportedError,
)
from gateway.PreviewRouter import createPreviewRouter  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class FakeAttachmentService:
    def __init__(self) -> None:
        self._items: dict[str, tuple[Attachment, bytes]] = {}

    def add(self, aid: str, filename: str, mime: str, data: bytes) -> Attachment:
        att = Attachment(
            attachment_id=aid, filename=filename, mime_type=mime,
            size=len(data), source="web_upload",
        )
        self._items[aid] = (att, data)
        return att

    def list(self, session_id: str):
        return [v[0] for v in self._items.values()]

    def get(self, session_id: str, aid: str):
        return self._items[aid][0] if aid in self._items else None

    def loadContent(self, session_id: str, aid: str):
        return self._items[aid][1] if aid in self._items else None

    def createAttachment(self, **kw):  # pragma: no cover
        raise NotImplementedError

    def delete(self, session_id: str, aid: str) -> None:
        self._items.pop(aid, None)


def _makeDocx(text: str) -> bytes:
    from docx import Document
    doc = Document()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _makeXlsx(sheet: str, rows: list[list]) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _makePdf(text: str) -> bytes:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return buf.getvalue()


class DocumentParserTest(unittest.TestCase):
    def test_text(self):
        d = DocumentParser(ParseConfig()).parseAttachment(b"hello world", "text/plain", "t.txt")
        self.assertIn("hello world", d.text)
        self.assertEqual(d.page_count, 1)
        self.assertEqual(d.parser, "local")

    def test_docx(self):
        data = _makeDocx("Quarterly revenue was 100 million.")
        d = DocumentParser(ParseConfig()).parseAttachment(data, DOCX_MIME, "r.docx")
        self.assertIn("Quarterly revenue", d.text)

    def test_xlsx_tables(self):
        data = _makeXlsx("Sheet1", [["A", "B"], ["1", "2"]])
        d = DocumentParser(ParseConfig()).parseAttachment(data, XLSX_MIME, "r.xlsx")
        self.assertIn("Sheet1", d.text)
        self.assertEqual(len(d.tables), 1)
        self.assertEqual(d.tables[0][0], ["A", "B"])

    def test_pdf_local(self):
        # A text-rich PDF: auto routing should keep the local path (good text layer).
        text = "The company reported revenue of 1234 million yuan in 2024, up 15 percent."
        data = _makePdf(text)
        d = DocumentParser(ParseConfig(method="local")).parseAttachment(data, "application/pdf", "r.pdf")
        self.assertIn("1234", d.text)
        self.assertEqual(d.parser, "local")

    def test_pdf_auto_rich_text_stays_local(self):
        text = ("The company reported revenue of 1234 million yuan in 2024, up 15 percent. "
                "Gross margin improved to 30 percent and net profit reached 200 million.")
        data = _makePdf(text)
        d = DocumentParser(ParseConfig(method="auto")).parseAttachment(data, "application/pdf", "r.pdf")
        self.assertEqual(d.parser, "local")
        self.assertIn("1234", d.text)

    def test_pdf_auto_short_clean_text_stays_local(self):
        # Regression: a short-but-clean text layer must not be misrouted to OCR.
        # The old ``average_chars < 40`` clause forced multimodal OCR here (~27
        # compact chars) and hard-failed when no backend was configured.
        data = _makePdf("Revenue grew 15 percent in 2024.")
        d = DocumentParser(ParseConfig(method="auto")).parseAttachment(data, "application/pdf", "r.pdf")
        self.assertEqual(d.parser, "local")
        self.assertIn("Revenue", d.text)

    def test_unsupported(self):
        with self.assertRaises(DocumentParseError):
            DocumentParser(ParseConfig()).parseAttachment(b"x", "application/zip", "x.zip")

    def test_multimodal_required_without_backend_raises(self):
        # Forced multimodal with no backend -> clear error (plan: single-page failure handling).
        data = _makePdf("short")
        with self.assertRaises(DocumentParseError):
            DocumentParser(ParseConfig(method="multimodal")).parseAttachment(
                data, "application/pdf", "r.pdf"
            )


class DocumentPreviewServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        self.cache_dir = Path(self._tmp)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _service(self, attach: FakeAttachmentService) -> DocumentPreviewService:
        return DocumentPreviewService(
            attach, DocumentParser(ParseConfig()), ParseConfig(),
            cache_dir=self.cache_dir, max_workers=2,
        )

    def test_text_preview_flow(self):
        attach = FakeAttachmentService()
        attach.add("a1", "t.txt", "text/plain", b"page one content here")
        preview = self._service(attach)
        m = preview.prepare("s1", "a1")
        self.assertEqual(m["status"], "parsing")
        m = preview.waitForPreview("s1", "a1", timeout=10)
        self.assertIn(m["status"], {"ready", "warning"})
        self.assertEqual(m["page_count"], 1)
        page = preview.getPage("s1", "a1", 1)
        self.assertIn("page one content", page["markdown"])
        with self.assertRaises(DocumentPreviewLocatorError):
            preview.getPage("s1", "a1", 99)

    def test_docx_preview_with_table(self):
        attach = FakeAttachmentService()
        attach.add("a2", "r.docx", DOCX_MIME, _makeDocx("Body paragraph text."))
        preview = self._service(attach)
        preview.prepare("s2", "a2")
        m = preview.waitForPreview("s2", "a2", timeout=10)
        self.assertIn(m["status"], {"ready", "warning"})

    def test_unsupported_attachment(self):
        attach = FakeAttachmentService()
        attach.add("a3", "x.zip", "application/zip", b"pk")
        preview = self._service(attach)
        with self.assertRaises(DocumentPreviewUnsupportedError):
            preview.prepare("s3", "a3")

    def test_manifest_cached_on_second_call(self):
        attach = FakeAttachmentService()
        attach.add("a4", "t.txt", "text/plain", b"cached content")
        preview = self._service(attach)
        preview.prepare("s4", "a4")
        preview.waitForPreview("s4", "a4", timeout=10)
        m2 = preview.getManifest("s4", "a4")
        self.assertIn(m2["status"], {"ready", "warning"})


class PreviewRouterTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_router_endpoints(self):
        attach = FakeAttachmentService()
        attach.add("a1", "t.txt", "text/plain", b"router page text")
        preview = DocumentPreviewService(
            attach, DocumentParser(ParseConfig()), ParseConfig(),
            cache_dir=Path(self._tmp), max_workers=2,
        )
        app = FastAPI()
        app.include_router(createPreviewRouter(preview))
        client = TestClient(app)

        r = client.post("/attachments/a1/preview/prepare?session_id=s1")
        self.assertEqual(r.status_code, 200)
        preview.waitForPreview("s1", "a1", timeout=10)

        r = client.get("/attachments/a1/preview?session_id=s1")
        self.assertEqual(r.status_code, 200)
        self.assertIn(r.json()["status"], {"ready", "warning"})

        r = client.get("/attachments/a1/preview/pages/1?session_id=s1")
        self.assertEqual(r.status_code, 200)
        self.assertIn("router page text", r.json()["markdown"])

        # Out-of-range page -> 422.
        r = client.get("/attachments/a1/preview/pages/99?session_id=s1")
        self.assertEqual(r.status_code, 422)

        # Missing attachment -> 404.
        r = client.get("/attachments/nope/preview?session_id=s1")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
