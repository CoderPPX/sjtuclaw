"""Regression tests: read_attachment / read_file parse PDF/DOCX/XLSX via
DocumentParser instead of returning 'binary, not decoded' or garbled raw bytes.

Before the fix, a PDF attachment reached the LLM as either a refusal
("binary, not decoded") or UTF-8-garbled raw bytes (%PDF-1.7...), because the
read tools never invoked DocumentParser. These tests pin the fixed behavior:
document attachments/files are parsed into readable text, and the tools degrade
gracefully when no parser is injected (backward compatibility for tests/CLI).
"""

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

import gateway.AttachmentStore as AS  # noqa: E402
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore  # noqa: E402
from agent.documents.DocumentConfig import ParseConfig  # noqa: E402
from agent.documents.DocumentParser import DocumentParser  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.WorkspaceTools import ReadAttachmentTool, ReadFileTool  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402


def _makePdf(text: str) -> bytes:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def _call(name: str, args: dict, sid: str) -> ToolCall:
    return ToolCall(tool_call_id="t", tool_name=name, arguments=args, session_id=sid)


class ReadAttachmentPdfParseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.idx = AttachmentIndex(AttachmentStore())
        self.parser = DocumentParser(ParseConfig(method="auto"), None)
        self.tool = ReadAttachmentTool(self.idx, self.parser)
        self.sid = "s1"

    def tearDown(self) -> None:
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pdf_attachment_parsed(self) -> None:
        att = self.idx.createAttachment(
            self.sid, _makePdf("Secret keyword WATERMELON on page one."),
            "r.pdf", "application/pdf", "upload",
        )
        r = self.tool.execute(_call("read_attachment", {"attachment_id": att.attachment_id}, self.sid))
        self.assertFalse(r.is_error)
        self.assertIn("WATERMELON", r.result)
        self.assertIn("parsed", r.result)

    def test_pdf_attachment_without_parser_falls_back(self) -> None:
        # Backward compat: no parser injected -> binary summary (not an error).
        tool = ReadAttachmentTool(self.idx)
        att = self.idx.createAttachment(
            self.sid, _makePdf("Secret keyword WATERMELON on page one."),
            "r.pdf", "application/pdf", "upload",
        )
        r = tool.execute(_call("read_attachment", {"attachment_id": att.attachment_id}, self.sid))
        self.assertIn("binary, not decoded", r.result)


class ReadFilePdfParseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.parser = DocumentParser(ParseConfig(method="auto"), None)
        self.wm = WorkspaceManager()
        self.ws = self.wm.bindWorkspace("s2", self.tmp)
        self.tool = ReadFileTool(self.wm, self.parser)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pdf_workspace_file_parsed(self) -> None:
        self.ws.root_path.joinpath("r.pdf").write_bytes(_makePdf("Secret keyword WATERMELON."))
        r = self.tool.execute(_call("read_file", {"path": "r.pdf"}, "s2"))
        self.assertFalse(r.is_error)
        self.assertIn("WATERMELON", r.result)

    def test_text_file_still_decodes(self) -> None:
        # Non-document text files still go through the UTF-8 decode path.
        self.ws.root_path.joinpath("r.txt").write_text("plain text EGGPLANT")
        r = self.tool.execute(_call("read_file", {"path": "r.txt"}, "s2"))
        self.assertFalse(r.is_error)
        self.assertIn("EGGPLANT", r.result)


if __name__ == "__main__":
    unittest.main()
