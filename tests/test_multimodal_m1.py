"""M1 multimodal input tests: UserMessage image fields, image validation,
adapter image blocks, ContextBuilder hydration, and AgentRuntime binding.

Plan (prompts/multimodal.md) test checklist items 1-6, 8 (input side).
"""

from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment  # noqa: E402
from agent.attachments.ImageValidator import (  # noqa: E402
    ImageValidationError, isImageMime, validateImage,
)
from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.documents.DocumentConfig import ImageConfig  # noqa: E402
from agent.providers.AnthropicAdapter import AnthropicAdapter  # noqa: E402
from agent.providers.OpenAIAdapter import OpenAIAdapter  # noqa: E402
from agent.runtime.AgentRuntime import AgentRuntime  # noqa: E402
from agent.runtime.Messages import (  # noqa: E402
    ImageContent,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.sessions.Session import Session  # noqa: E402

# Minimal valid 1x1 PNG (correct magic bytes \x89PNG\r\n\x1a\n).
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeAttachmentService:
    """In-memory AttachmentService for hydration/binding tests."""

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

    def createAttachment(self, **kw):  # pragma: no cover - not used here
        raise NotImplementedError

    def delete(self, session_id: str, aid: str) -> None:
        self._items.pop(aid, None)


class FakeSessionManager:
    def __init__(self, session: Session) -> None:
        self._s = session

    def loadOrGet(self, sid: str):
        return self._s

    def save(self, sid: str) -> bool:
        return True


class UserMessageSerializationTest(unittest.TestCase):
    def test_attachment_ids_persisted_images_not(self):
        msg = UserMessage(content="hi", attachment_ids=["a1", "a2"])
        msg.setImages([ImageContent("image/png", b"\x89PNGxxx")])
        d = msg.toDict()
        self.assertEqual(d["attachment_ids"], ["a1", "a2"])
        self.assertNotIn("images", d)
        # No raw image bytes leak into the persisted dict.
        self.assertNotIn(b"\x89PNGxxx", str(d).encode("utf-8", "ignore"))

    def test_round_trip_restores_attachment_ids_not_images(self):
        msg = UserMessage(content="hi", attachment_ids=["a1"])
        msg.setImages([ImageContent("image/png", b"data")])
        rt = UserMessage.fromDict(msg.toDict())
        self.assertEqual(rt.attachment_ids, ["a1"])
        self.assertEqual(rt.images, [])


class ImageValidatorTest(unittest.TestCase):
    def test_valid_png_passes(self):
        validateImage(PNG_1X1, "image/png", ImageConfig())  # no raise

    def test_disallowed_mime_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(PNG_1X1, "image/svg+xml", ImageConfig())

    def test_magic_mismatch_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(b"not really a png", "image/png", ImageConfig())

    def test_too_large_rejected(self):
        cfg = ImageConfig(max_bytes=8)
        with self.assertRaises(ImageValidationError):
            validateImage(PNG_1X1, "image/png", cfg)

    def test_empty_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(b"", "image/png", ImageConfig())

    def test_is_image_mime(self):
        cfg = ImageConfig()
        self.assertTrue(isImageMime("image/png", cfg))
        self.assertFalse(isImageMime("application/pdf", cfg))


class AdapterImageBlockTest(unittest.TestCase):
    def test_anthropic_image_block_round_trips(self):
        msg = UserMessage(content="describe this", attachment_ids=["a1"])
        msg.setImages([ImageContent("image/png", PNG_1X1)])
        req = AnthropicAdapter().buildRequest([msg])
        um = req["messages"][0]
        self.assertEqual(um["role"], "user")
        self.assertIsInstance(um["content"], list)
        img = um["content"][0]
        self.assertEqual(img["type"], "image")
        self.assertEqual(img["source"]["type"], "base64")
        self.assertEqual(img["source"]["media_type"], "image/png")
        self.assertEqual(base64.b64decode(img["source"]["data"]), PNG_1X1)
        self.assertEqual(um["content"][1]["type"], "text")
        self.assertEqual(um["content"][1]["text"], "describe this")

    def test_openai_image_url_round_trips(self):
        msg = UserMessage(content="describe this", attachment_ids=["a1"])
        msg.setImages([ImageContent("image/png", PNG_1X1)])
        req = OpenAIAdapter().buildRequest([msg])
        um = req["messages"][0]
        self.assertIsInstance(um["content"], list)
        img = [b for b in um["content"] if b.get("type") == "image_url"][0]
        url = img["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), PNG_1X1)

    def test_no_images_keeps_string_content(self):
        msg = UserMessage(content="plain text")
        for adapter in (AnthropicAdapter(), OpenAIAdapter()):
            req = adapter.buildRequest([msg])
            self.assertEqual(req["messages"][0]["content"], "plain text")


class AdapterToolBatchTest(unittest.TestCase):
    def test_anthropic_groups_consecutive_tool_calls_and_results(self):
        req = AnthropicAdapter().buildRequest([
            UserMessage(content="continue"),
            ToolCallMessage(
                content="",
                tool_call_id="call_a",
                tool_name="read_file",
                arguments={"path": "a.txt"},
            ),
            ToolCallMessage(
                content="",
                tool_call_id="call_b",
                tool_name="read_file",
                arguments={"path": "b.txt"},
            ),
            ToolResultMessage(
                tool_call_id="call_a",
                tool_name="read_file",
                result="A",
            ),
            ToolResultMessage(
                tool_call_id="call_b",
                tool_name="read_file",
                result="B",
            ),
        ])

        self.assertEqual(len(req["messages"]), 3)
        self.assertEqual(req["messages"][0], {"role": "user", "content": "continue"})

        assistant = req["messages"][1]
        self.assertEqual(assistant["role"], "assistant")
        self.assertEqual(
            [b["type"] for b in assistant["content"]],
            ["tool_use", "tool_use"],
        )
        self.assertEqual([b["id"] for b in assistant["content"]], ["call_a", "call_b"])

        tool_results = req["messages"][2]
        self.assertEqual(tool_results["role"], "user")
        self.assertEqual(
            [b["type"] for b in tool_results["content"]],
            ["tool_result", "tool_result"],
        )
        self.assertEqual(
            [b["tool_use_id"] for b in tool_results["content"]],
            ["call_a", "call_b"],
        )

    def test_openai_groups_consecutive_tool_calls(self):
        req = OpenAIAdapter().buildRequest([
            UserMessage(content="continue"),
            ToolCallMessage(
                content="",
                tool_call_id="call_a",
                tool_name="read_file",
                arguments={"path": "a.txt"},
            ),
            ToolCallMessage(
                content="",
                tool_call_id="call_b",
                tool_name="read_file",
                arguments={"path": "b.txt"},
            ),
            ToolResultMessage(
                tool_call_id="call_a",
                tool_name="read_file",
                result="A",
            ),
            ToolResultMessage(
                tool_call_id="call_b",
                tool_name="read_file",
                result="B",
            ),
        ])

        self.assertEqual(len(req["messages"]), 4)
        assistant = req["messages"][1]
        self.assertEqual(assistant["role"], "assistant")
        self.assertIsNone(assistant["content"])
        self.assertEqual(
            [tc["id"] for tc in assistant["tool_calls"]],
            ["call_a", "call_b"],
        )
        self.assertEqual(
            [m["tool_call_id"] for m in req["messages"][2:]],
            ["call_a", "call_b"],
        )


class ContextBuilderHydrationTest(unittest.TestCase):
    def test_hydrates_only_image_attachments(self):
        svc = FakeAttachmentService()
        svc.add("a1", "pic.png", "image/png", PNG_1X1)
        svc.add("a2", "notes.txt", "text/plain", b"hello")
        cb = ContextBuilder(RuntimeConfig())
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
        session = Session(workspace_path="/tmp")
        session.conversation.addMessage(
            UserMessage(content="see pic", attachment_ids=["a1", "a2"])
        )
        msgs = cb.build(session)
        um = [m for m in msgs if isinstance(m, UserMessage)][0]
        self.assertEqual(len(um.images), 1)
        self.assertEqual(um.images[0].mime_type, "image/png")
        self.assertEqual(um.images[0].data, PNG_1X1)

    def test_invalid_image_skipped(self):
        svc = FakeAttachmentService()
        svc.add("a1", "fake.png", "image/png", b"not a real png")
        cb = ContextBuilder(RuntimeConfig())
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
        session = Session(workspace_path="/tmp")
        session.conversation.addMessage(
            UserMessage(content="see pic", attachment_ids=["a1"])
        )
        msgs = cb.build(session)
        um = [m for m in msgs if isinstance(m, UserMessage)][0]
        self.assertEqual(um.images, [])


class AgentRuntimeBindingTest(unittest.TestCase):
    def test_prepare_binds_unbound_image_attachments(self):
        svc = FakeAttachmentService()
        svc.add("img1", "pic.png", "image/png", PNG_1X1)
        svc.add("doc1", "notes.txt", "text/plain", b"hello")
        session = Session(workspace_path="/tmp")
        cb = ContextBuilder(RuntimeConfig())
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
        rt = AgentRuntime(
            session_manager=FakeSessionManager(session),
            llm_client=None, context_builder=cb, compaction_manager=None,
            tool_registry=None, tool_executor=None, runtime_config=RuntimeConfig(),
        )
        rt._prepare("s1", "describe the picture", None)
        user_msgs = [m for m in session.conversation.getMessages()
                     if isinstance(m, UserMessage)]
        self.assertEqual(len(user_msgs), 1)
        # Only the image is bound; the text attachment stays in the manifest.
        self.assertEqual(user_msgs[0].attachment_ids, ["img1"])

    def test_prepare_does_not_rebind_already_bound(self):
        svc = FakeAttachmentService()
        svc.add("img1", "pic.png", "image/png", PNG_1X1)
        session = Session(workspace_path="/tmp")
        # Pre-existing user turn already bound to img1.
        session.conversation.addMessage(UserMessage(content="first", attachment_ids=["img1"]))
        cb = ContextBuilder(RuntimeConfig())
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
        rt = AgentRuntime(
            session_manager=FakeSessionManager(session),
            llm_client=None, context_builder=cb, compaction_manager=None,
            tool_registry=None, tool_executor=None, runtime_config=RuntimeConfig(),
        )
        rt._prepare("s1", "second message", None)
        user_msgs = [m for m in session.conversation.getMessages()
                     if isinstance(m, UserMessage)]
        # First turn keeps img1; second turn gets no new images (already bound).
        self.assertEqual(user_msgs[0].attachment_ids, ["img1"])
        self.assertEqual(user_msgs[1].attachment_ids, [])


if __name__ == "__main__":
    unittest.main()
