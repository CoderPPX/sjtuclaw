"""Vision-capability gates: a model without vision must not add new images.

Input side: new image uploads are not bound to a non-vision model's user turn
(historical images already bound to earlier turns keep flowing, provider may
error on them). Output side: model-generated images are not persisted for a
non-vision model, and an error notice is written into the conversation text.
Vision support is judged solely by the model's settings ``capabilities.vision``
(the same flag the webgui Settings dialog checkbox edits).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment  # noqa: E402
from agent.context.ContextBuilder import (  # noqa: E402
    VISION_CONSTRAINT,
    ContextBuilder,
)
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.documents.DocumentConfig import ImageConfig  # noqa: E402
from agent.integrations.shuiyuan.ExtractShuiyuanImagesTool import (  # noqa: E402
    ExtractShuiyuanImagesTool,
)
from agent.providers.AnthropicAdapter import AnthropicAdapter  # noqa: E402
from agent.providers.ModelCatalog import ModelCatalog  # noqa: E402
from agent.providers.ModelConfig import ModelSelection  # noqa: E402
from agent.runtime.AgentRuntime import AgentRuntime  # noqa: E402
from agent.runtime.ChatResponse import ChatResponse, GeneratedImage  # noqa: E402
from agent.runtime.Messages import (  # noqa: E402
    AssistantMessage,
    SystemMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.sessions.Session import Session  # noqa: E402
from agent.tools.Tool import Tool  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolDefinition import ToolDefinition  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402
from agent.tools.ToolResult import ToolResult  # noqa: E402

# Minimal valid 1x1 PNG (correct magic bytes \x89PNG\r\n\x1a\n).
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _write_catalog(path: Path) -> None:
    """A v3 catalog with a non-vision default plus a vision-capable model."""
    def model(vision: bool) -> dict:
        return {
            "max_tokens": 4096,
            "capabilities": {"tools": True, "vision": vision},
            "reasoning": {"wire_format": "none", "budgets": {}},
        }

    data = {
        "version": 3,
        "default": {"provider_id": "p1", "model_name": "no-vision"},
        "providers": {
            "p1": {
                "name": "P1",
                "protocol": "openai_chat",
                "base_url": "https://example.com/v1",
                "api_key": "test-key",
                "models": {
                    "no-vision": model(False),
                    "with-vision": model(True),
                },
            }
        },
    }
    path.write_text(json.dumps(data))


class FakeAttachmentService:
    """In-memory AttachmentService (list/get/loadContent + createAttachment)."""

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

    def createAttachment(self, session_id: str, content: bytes, filename: str,
                         mime_type: str, source: str = "model_generated"):
        aid = f"gen-{len(self._items) + 1}"
        att = Attachment(
            attachment_id=aid, filename=filename, mime_type=mime_type,
            size=len(content), source=source,
        )
        self._items[aid] = (att, content)
        return att

    def delete(self, session_id: str, aid: str) -> None:
        self._items.pop(aid, None)


class FakeSessionManager:
    def __init__(self, session: Session) -> None:
        self._s = session

    def loadOrGet(self, sid: str):
        return self._s

    def save(self, sid: str) -> bool:
        return True


class _NoCompaction:
    def compactIfNeeded(self, context, messages, tool_definitions=None) -> None:
        return None


class _ImageLLM:
    """Records the request messages and returns a fixed ChatResponse."""

    def __init__(self, images: list[GeneratedImage]) -> None:
        self.images = images
        self.received: list | None = None

    def chat(self, messages, definitions):
        self.received = messages
        return ChatResponse(assistant_message="ok", images=self.images)


def _make_runtime(catalog, session, svc=None, llm=None) -> AgentRuntime:
    cb = ContextBuilder(RuntimeConfig())
    if svc is not None:
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
    registry = ToolRegistry()
    return AgentRuntime(
        session_manager=FakeSessionManager(session),
        llm_client=llm,
        context_builder=cb,
        compaction_manager=_NoCompaction(),
        tool_registry=registry,
        tool_executor=ToolExecutor(registry),
        runtime_config=RuntimeConfig(),
        model_catalog=catalog,
    )


class VisionCapabilityHelperTest(unittest.TestCase):
    def test_permissive_without_catalog(self) -> None:
        session = Session(session_id="s1", workspace_path="/tmp")
        rt = _make_runtime(None, session)
        self.assertTrue(rt._visionSupported())
        self.assertTrue(rt._visionSupportedFor(session))

    def test_resolve_error_is_permissive(self) -> None:
        session = Session(session_id="s1", workspace_path="/tmp")
        catalog = mock.Mock()
        catalog.resolve.side_effect = RuntimeError("boom")
        rt = _make_runtime(catalog, session)
        self.assertTrue(rt._visionSupportedFor(session))

    def test_current_context_error_is_permissive(self) -> None:
        session = Session(session_id="s1", workspace_path="/tmp")
        catalog = mock.Mock()
        catalog.currentContext.side_effect = RuntimeError("boom")
        rt = _make_runtime(catalog, session)
        self.assertTrue(rt._visionSupported())


class InputVisionGateTest(unittest.TestCase):
    def _runtime_for_input(self, catalog, session, svc):
        return _make_runtime(catalog, session, svc=svc)

    def test_new_image_not_bound_for_non_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            svc.add("img1", "pic.png", "image/png", PNG_1X1)
            session = Session(session_id="s1", workspace_path="/tmp")
            rt = self._runtime_for_input(catalog, session, svc)
            rt._prepare("s1", "describe the picture", None)
            msgs = session.conversation.getMessages()
            user_msgs = [m for m in msgs if isinstance(m, UserMessage)]
            self.assertEqual(len(user_msgs), 1)
            # Image not bound -> no image block in the outgoing JSON message.
            self.assertEqual(user_msgs[0].attachmentIds, [])
            # The user's message text is NOT rewritten with the notice.
            self.assertEqual(user_msgs[0].content, "describe the picture")
            # The skip is reported as a synthetic tool_use + tool_result error.
            calls = [m for m in msgs if isinstance(m, ToolCallMessage)]
            results = [m for m in msgs if isinstance(m, ToolResultMessage)]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].toolName, "upload_attachment")
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].toolCallId, calls[0].toolCallId)
            self.assertTrue(results[0].isError)
            self.assertIn("不支持视觉输入", results[0].result)

    def test_new_image_bound_for_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            svc.add("img1", "pic.png", "image/png", PNG_1X1)
            session = Session(session_id="s1", workspace_path="/tmp")
            session.modelSelection = ModelSelection(
                provider_id="p1", model_name="with-vision"
            )
            rt = self._runtime_for_input(catalog, session, svc)
            rt._prepare("s1", "describe the picture", None)
            user_msgs = [m for m in session.conversation.getMessages()
                         if isinstance(m, UserMessage)]
            self.assertEqual(user_msgs[0].attachmentIds, ["img1"])
            self.assertNotIn("不支持视觉输入", user_msgs[0].content)
            # No synthetic tool pair for a vision-capable model.
            calls = [m for m in session.conversation.getMessages()
                     if isinstance(m, ToolCallMessage)]
            self.assertEqual(calls, [])


class OutputVisionGateTest(unittest.TestCase):
    def test_generated_images_not_persisted_for_non_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            session = Session(session_id="s1", workspace_path="/tmp")
            llm = _ImageLLM([GeneratedImage(mime_type="image/png", data=PNG_1X1)])
            rt = _make_runtime(catalog, session, svc=svc, llm=llm)
            result = rt.run("s1", "hi")
            # No model-generated attachment is persisted.
            generated = [a for a in svc.list("s1")
                         if a.source == "model_generated"]
            self.assertEqual(generated, [])
            # The error notice rides in the assistant turn's text.
            self.assertIn("不支持图像输出", result)
            self.assertIn("已丢弃", result)
            assistant_msgs = [m for m in session.conversation.getMessages()
                              if isinstance(m, AssistantMessage)]
            self.assertTrue(assistant_msgs)
            self.assertIn("不支持图像输出", assistant_msgs[-1].content)

    def test_generated_images_persisted_for_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            session = Session(session_id="s1", workspace_path="/tmp")
            session.modelSelection = ModelSelection(
                provider_id="p1", model_name="with-vision"
            )
            llm = _ImageLLM([GeneratedImage(mime_type="image/png", data=PNG_1X1)])
            rt = _make_runtime(catalog, session, svc=svc, llm=llm)
            result = rt.run("s1", "hi")
            generated = [a for a in svc.list("s1")
                         if a.source == "model_generated"]
            self.assertEqual(len(generated), 1)
            self.assertEqual(generated[0].mime_type, "image/png")
            # No notice for a vision-capable model.
            self.assertEqual(result, "ok")
            self.assertNotIn("不支持图像输出", result)


class HistoricalImagePreservationTest(unittest.TestCase):
    def test_historical_images_still_sent_for_non_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            svc.add("img1", "pic.png", "image/png", PNG_1X1)
            session = Session(session_id="s1", workspace_path="/tmp")
            # A pre-existing turn already bound to an image (e.g. from when a
            # vision model was active).
            session.conversation.addMessage(
                UserMessage(content="first", attachment_ids=["img1"])
            )
            llm = _ImageLLM([])
            rt = _make_runtime(catalog, session, svc=svc, llm=llm)
            rt.run("s1", "hi")
            # The request the mock LLM received still carries the hydrated
            # historical image block: we do NOT strip existing images.
            self.assertIsNotNone(llm.received)
            hist = [m for m in llm.received
                    if isinstance(m, UserMessage) and m.attachmentIds]
            self.assertEqual(len(hist), 1)
            self.assertEqual(hist[0].attachmentIds, ["img1"])
            self.assertEqual(len(hist[0].images), 1)
            self.assertEqual(hist[0].images[0].mime_type, "image/png")
            # The new turn's message gains no new image binding.
            new_turn = [m for m in llm.received
                        if isinstance(m, UserMessage) and not m.attachmentIds]
            self.assertTrue(new_turn)


class _ImageAddingTool(Tool):
    """adds_images-declaring tool whose execution would create an attachment."""

    def __init__(self, name: str = "extract_shuiyuan_images") -> None:
        self._name = name
        self.ran = False
        self.created = 0
        self._svc: FakeAttachmentService | None = None

    def attach_service(self, svc: FakeAttachmentService) -> None:
        self._svc = svc

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self._name, safety_level="read_only", adds_images=True,
        )

    def execute(self, tc: ToolCall) -> ToolResult:
        self.ran = True
        if self._svc is not None:
            self._svc.createAttachment(
                session_id=tc.sessionId or "s1",
                content=PNG_1X1, filename="x.png", mime_type="image/png",
                source="shuiyuan_image",
            )
            self.created += 1
        return ToolResult(
            tool_call_id=tc.toolCallId, tool_name=self._name, result="ok",
        )


def _runtime_with_tool(catalog, session, tool, svc=None) -> AgentRuntime:
    cb = ContextBuilder(RuntimeConfig())
    if svc is not None:
        cb.setAttachmentService(svc)
        cb.setImageConfig(ImageConfig())
    registry = ToolRegistry()
    registry.register(tool)
    return AgentRuntime(
        session_manager=FakeSessionManager(session),
        llm_client=None,
        context_builder=cb,
        compaction_manager=_NoCompaction(),
        tool_registry=registry,
        tool_executor=ToolExecutor(registry),
        runtime_config=RuntimeConfig(),
        model_catalog=catalog,
    )


class AddsImagesFlagTest(unittest.TestCase):
    def test_extract_shuiyuan_images_declares_adds_images(self) -> None:
        tool = ExtractShuiyuanImagesTool(client=None, attachment_service=None)
        self.assertEqual(tool.definition.name, "extract_shuiyuan_images")
        self.assertTrue(tool.definition.addsImages)

    def test_plain_tool_defaults_to_false(self) -> None:
        self.assertFalse(ToolDefinition(name="read_file").addsImages)


class ToolVisionGateTest(unittest.TestCase):
    def test_image_adding_tool_rejected_for_non_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            session = Session(session_id="s1", workspace_path="/tmp")
            tool = _ImageAddingTool()
            tool.attach_service(svc)
            rt = _runtime_with_tool(catalog, session, tool, svc=svc)
            selection = ModelSelection(provider_id="p1", model_name="no-vision")
            with catalog.activate(selection):
                result = rt._executeWithApproval(
                    "s1",
                    ToolCall(
                        tool_call_id="tc1",
                        tool_name="extract_shuiyuan_images",
                        arguments={"topic_id": 42},
                    ),
                    session.conversation,
                    None,
                )
            self.assertTrue(result.isError)
            self.assertIn("不支持视觉输入", result.result)
            # The tool never ran -> no image attachment was created.
            self.assertFalse(tool.ran)
            self.assertEqual(len(svc.list("s1")), 0)

    def test_image_adding_tool_allowed_for_vision_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            session = Session(session_id="s1", workspace_path="/tmp")
            tool = _ImageAddingTool()
            tool.attach_service(svc)
            rt = _runtime_with_tool(catalog, session, tool, svc=svc)
            selection = ModelSelection(provider_id="p1", model_name="with-vision")
            with catalog.activate(selection):
                result = rt._executeWithApproval(
                    "s1",
                    ToolCall(
                        tool_call_id="tc1",
                        tool_name="extract_shuiyuan_images",
                        arguments={"topic_id": 42},
                    ),
                    session.conversation,
                    None,
                )
            self.assertFalse(result.isError)
            self.assertTrue(tool.ran)
            self.assertEqual(tool.created, 1)
            self.assertEqual(len(svc.list("s1")), 1)

    def test_no_catalog_is_permissive(self) -> None:
        session = Session(session_id="s1", workspace_path="/tmp")
        tool = _ImageAddingTool()
        rt = _runtime_with_tool(None, session, tool)
        result = rt._executeWithApproval(
            "s1",
            ToolCall(
                tool_call_id="tc1",
                tool_name="extract_shuiyuan_images",
                arguments={"topic_id": 42},
            ),
            session.conversation,
            None,
        )
        self.assertFalse(result.isError)
        self.assertTrue(tool.ran)


class UploadSkipWireTest(unittest.TestCase):
    def test_anthropic_serializes_upload_skip_tool_pair(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            svc = FakeAttachmentService()
            svc.add("img1", "pic.png", "image/png", PNG_1X1)
            session = Session(session_id="s1", workspace_path="/tmp")
            rt = _make_runtime(catalog, session, svc=svc)
            rt._prepare("s1", "describe the picture", None)
            req = AnthropicAdapter().buildRequest(
                session.conversation.getMessages()
            )
            msgs = req["messages"]
            # Alternating roles — no consecutive same-role messages (Anthropic
            # rejects those).
            for a, b in zip(msgs, msgs[1:]):
                self.assertNotEqual(a["role"], b["role"])
            blocks = [
                block
                for m in msgs
                if isinstance(m["content"], list)
                for block in m["content"]
            ]
            tool_use = [b for b in blocks if b.get("type") == "tool_use"]
            tool_result = [b for b in blocks if b.get("type") == "tool_result"]
            self.assertEqual(len(tool_use), 1)
            self.assertEqual(tool_use[0]["name"], "upload_attachment")
            self.assertEqual(len(tool_result), 1)
            self.assertEqual(
                tool_result[0]["tool_use_id"], tool_use[0]["id"]
            )
            self.assertTrue(
                "不支持视觉输入" in tool_result[0]["content"]
            )


class SystemPromptVisionConstraintTest(unittest.TestCase):
    def test_non_vision_run_prepends_constraint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            session = Session(session_id="s1", workspace_path="/tmp")
            llm = _ImageLLM([])
            rt = _make_runtime(catalog, session, llm=llm)
            rt.run("s1", "hi")
            self.assertIsNotNone(llm.received)
            self.assertIsInstance(llm.received[0], SystemMessage)
            self.assertEqual(llm.received[0].content, VISION_CONSTRAINT)

    def test_vision_run_omits_constraint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            _write_catalog(path)
            catalog = ModelCatalog(path)
            session = Session(session_id="s1", workspace_path="/tmp")
            session.modelSelection = ModelSelection(
                provider_id="p1", model_name="with-vision"
            )
            llm = _ImageLLM([])
            rt = _make_runtime(catalog, session, llm=llm)
            rt.run("s1", "hi")
            self.assertIsNotNone(llm.received)
            self.assertIsInstance(llm.received[0], SystemMessage)
            self.assertNotEqual(llm.received[0].content, VISION_CONSTRAINT)


if __name__ == "__main__":
    unittest.main()
