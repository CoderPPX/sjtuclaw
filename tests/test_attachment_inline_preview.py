from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import gateway.AttachmentStore as attachment_store_module
from agent.attachments.Attachment import SOURCE_WEB_UPLOAD
from gateway.AttachmentRouter import createAttachmentRouter
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore


class AttachmentInlinePreviewTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._original_root = attachment_store_module.ATTACHMENTS_ROOT
        attachment_store_module.ATTACHMENTS_ROOT = Path(self._tmp.name)
        self.store = AttachmentStore()
        self.index = AttachmentIndex(self.store)
        self.attachment = self.index.createAttachment(
            session_id="session-1",
            content=b"%PDF-1.4 preview",
            filename="research.pdf",
            mime_type="application/pdf",
            source=SOURCE_WEB_UPLOAD,
        )
        app = FastAPI()
        app.include_router(createAttachmentRouter(self.store, self.index))
        self.client = TestClient(app)

    def tearDown(self) -> None:
        attachment_store_module.ATTACHMENTS_ROOT = self._original_root
        self._tmp.cleanup()

    def test_default_response_remains_download(self) -> None:
        response = self.client.get(
            f"/attachments/{self.attachment.attachment_id}",
            params={"session_id": "session-1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-disposition"].startswith("attachment;"))

    def test_inline_response_can_render_in_browser(self) -> None:
        response = self.client.get(
            f"/attachments/{self.attachment.attachment_id}",
            params={"session_id": "session-1", "inline": "true"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.headers["content-disposition"].startswith("inline;"))

    def test_pdf_extension_normalizes_generic_inline_mime(self) -> None:
        attachment = self.index.createAttachment(
            session_id="session-1", content=b"%PDF-1.7 synthetic",
            filename="scan.pdf", mime_type="application/octet-stream",
            source=SOURCE_WEB_UPLOAD,
        )
        response = self.client.get(
            f"/attachments/{attachment.attachment_id}",
            params={"session_id": "session-1", "inline": "true"},
        )
        self.assertEqual(response.headers["content-type"], "application/pdf")


if __name__ == "__main__":
    unittest.main()
