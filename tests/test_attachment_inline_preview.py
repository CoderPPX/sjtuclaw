from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import gateway.AttachmentStore as attachment_store_module
from agent.attachments.Attachment import SOURCE_WEB_UPLOAD
from gateway.AttachmentRouter import createAttachmentRouter
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from agent.conversations.ConversationRepository import ConversationRepository
from agent.conversations.Conversation import ConversationRecord
from PIL import Image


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
        self.repo = ConversationRepository(Path(self._tmp.name) / "db.sqlite")
        self.repo.initializeSync()
        self.repo.createSync(ConversationRecord(owner_type="session", owner_id="session-1", title="test", workspace_path=self._tmp.name))
        self.repo.createSync(ConversationRecord(owner_type="chat", owner_id="chat-1", title="test"))
        app.include_router(createAttachmentRouter(self.store, self.index, self.repo))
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

    def test_active_and_spoofed_attachments_cannot_render_as_html(self) -> None:
        for filename, mime in (("page.html", "text/html"), ("image.svg", "image/svg+xml"),
                               ("fake.pdf", "application/pdf"), ("fake.png", "image/png")):
            with self.subTest(filename=filename):
                attachment = self.index.createAttachment("session-1", b"<script>fetch('/config/models')</script>", filename, mime, SOURCE_WEB_UPLOAD)
                response = self.client.get(f"/attachments/{attachment.attachment_id}", params={"session_id":"session-1", "inline":"true"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["content-type"], "application/octet-stream")
                self.assertTrue(response.headers["content-disposition"].startswith("attachment;"))
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                self.assertIn("sandbox", response.headers["content-security-policy"])
                self.assertEqual(response.content, b"<script>fetch('/config/models')</script>")

    def test_verified_image_uses_actual_type_not_upload_mime(self) -> None:
        buffer = BytesIO()
        Image.new("RGB", (2, 2), "red").save(buffer, format="PNG")
        attachment = self.index.createAttachment("session-1", buffer.getvalue(), "image.html", "text/html", SOURCE_WEB_UPLOAD)
        response = self.client.get(f"/attachments/{attachment.attachment_id}", params={"session_id":"session-1", "inline":"true"})
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertTrue(response.headers["content-disposition"].startswith("inline;"))

    def test_upload_requires_existing_owner_and_rejects_paths(self) -> None:
        for owner in ("missing", "../outside", "/tmp/outside", "..\\outside"):
            response = self.client.post("/attachments", params={"session_id":owner}, files={"file":("x.txt", b"content", "text/plain")})
            self.assertIn(response.status_code, {404, 422})
        response = self.client.post("/attachments", params={"chat_id":"chat-1"}, files={"file":("../../display.html", b"text", "text/html")})
        self.assertEqual(response.status_code, 200)
        aid = response.json()["attachment_id"]
        self.assertEqual(self.store.getPath("chat-1", aid).name, aid)
        self.assertEqual(self.store.load("chat-1", aid), b"text")
        self.assertEqual(self.client.get(f"/attachments/{aid}", params={"session_id":"session-1"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/attachments/{aid}", params={"chat_id":"missing"}).status_code, 404)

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
