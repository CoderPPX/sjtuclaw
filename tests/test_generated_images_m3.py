"""M3 model-generated image tests: extraction, persistence, event serialization."""

from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment, SOURCE_MODEL_GENERATED  # noqa: E402
from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.documents.DocumentConfig import ImageConfig  # noqa: E402
from agent.providers.OpenAIAdapter import _extractImages  # noqa: E402
from agent.runtime.AgentRuntime import AgentRuntime  # noqa: E402
from agent.runtime.ChatResponse import GeneratedImage  # noqa: E402
from agent.runtime.StreamEvents import ImageEvent  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from gateway.GatewayServer import _serializeEvent  # noqa: E402

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeAttachService:
    def __init__(self) -> None:
        self.created: list[Attachment] = []
        self._contents: dict[str, bytes] = {}

    def createAttachment(self, session_id, content, filename, mime_type, source,
                         original_path=None, **_):
        att = Attachment(
            attachment_id=f"gen{len(self.created) + 1}", filename=filename,
            mime_type=mime_type, size=len(content), source=source,
        )
        self.created.append(att)
        self._contents[att.attachment_id] = content
        return att

    def list(self, session_id):
        return list(self.created)

    def get(self, session_id, aid):
        return next((a for a in self.created if a.attachment_id == aid), None)

    def loadContent(self, session_id, aid):
        return self._contents.get(aid)

    def delete(self, session_id, aid) -> None:
        self.created = [a for a in self.created if a.attachment_id != aid]


class FakeSessionManager:
    def __init__(self, session):
        self._s = session

    def loadOrGet(self, sid):
        return self._s

    def save(self, sid) -> bool:
        return True


def _buildRuntime(svc: FakeAttachService) -> AgentRuntime:
    cb = ContextBuilder(RuntimeConfig())
    cb.setAttachmentService(svc)
    cb.setImageConfig(ImageConfig())
    return AgentRuntime(
        session_manager=FakeSessionManager(Session(workspace_path="/tmp")),
        llm_client=None, context_builder=cb, compaction_manager=None,
        tool_registry=None, tool_executor=None, runtime_config=RuntimeConfig(),
    )


class ExtractImagesTest(unittest.TestCase):
    def test_b64_images(self):
        b64 = base64.b64encode(PNG_1X1).decode("ascii")
        imgs = _extractImages([{"b64_json": b64, "mime_type": "image/png"}])
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0].data, PNG_1X1)
        self.assertEqual(imgs[0].mime_type, "image/png")

    def test_url_images(self):
        imgs = _extractImages([{"url": "https://example.com/a.png"}])
        self.assertEqual(len(imgs), 1)
        self.assertIsNone(imgs[0].data)
        self.assertEqual(imgs[0].url, "https://example.com/a.png")

    def test_empty_and_invalid(self):
        self.assertEqual(_extractImages(None), [])
        self.assertEqual(_extractImages([]), [])
        # Invalid b64 is skipped, not raised.
        self.assertEqual(_extractImages([{"b64_json": "!!!not-base64!!!"}]), [])

    def test_object_attrs(self):
        class _Img:
            def __init__(self, **kw):
                self.__dict__.update(kw)
        b64 = base64.b64encode(PNG_1X1).decode("ascii")
        imgs = _extractImages([_Img(b64_json=b64, mime_type="image/jpeg")])
        self.assertEqual(imgs[0].mime_type, "image/jpeg")
        self.assertEqual(imgs[0].data, PNG_1X1)


class PersistGeneratedImagesTest(unittest.TestCase):
    def test_persists_and_emits_event(self):
        svc = FakeAttachService()
        rt = _buildRuntime(svc)
        events = []
        rt._persistGeneratedImages(
            "s1", [GeneratedImage(mime_type="image/png", data=PNG_1X1)],
            on_event=events.append,
        )
        self.assertEqual(len(svc.created), 1)
        att = svc.created[0]
        self.assertEqual(att.source, SOURCE_MODEL_GENERATED)
        self.assertTrue(att.filename.endswith(".png"))
        self.assertEqual(len(events), 1)
        self.assertIsInstance(events[0], ImageEvent)
        self.assertEqual(events[0].attachment_id, att.attachment_id)
        self.assertEqual(events[0].mime_type, "image/png")

    def test_url_only_skipped(self):
        svc = FakeAttachService()
        rt = _buildRuntime(svc)
        events = []
        rt._persistGeneratedImages(
            "s1", [GeneratedImage(url="https://example.com/x.png")],
            on_event=events.append,
        )
        self.assertEqual(len(svc.created), 0)
        self.assertEqual(len(events), 0)

    def test_no_event_callback(self):
        svc = FakeAttachService()
        rt = _buildRuntime(svc)
        # on_event=None (non-streaming) still persists, just doesn't emit.
        rt._persistGeneratedImages(
            "s1", [GeneratedImage(mime_type="image/png", data=PNG_1X1)],
            on_event=None,
        )
        self.assertEqual(len(svc.created), 1)


class ImageEventSerializationTest(unittest.TestCase):
    def test_serialize(self):
        ev = ImageEvent(attachment_id="a1", filename="generated_1.png", mime_type="image/png")
        d = _serializeEvent(ev)
        self.assertEqual(d["type"], "image")
        self.assertEqual(d["attachment_id"], "a1")
        self.assertEqual(d["filename"], "generated_1.png")
        self.assertEqual(d["mime_type"], "image/png")


if __name__ == "__main__":
    unittest.main()
