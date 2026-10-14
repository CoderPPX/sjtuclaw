"""Phase 4 migration runner tests against PydanticAI TestModel."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

try:
    from pydantic_ai import ModelRetry, RunContext, ToolReturn
    from pydantic_ai.messages import ModelRequest, ToolReturnPart
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.toolsets import FunctionToolset
except ImportError:  # pragma: no cover - active interpreter dependent
    PYDANTIC_AI_AVAILABLE = False
else:
    PYDANTIC_AI_AVAILABLE = True

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import SOURCE_FORUM_AVATAR, Attachment  # noqa: E402
from agent.conversations.Conversation import ConversationRecord  # noqa: E402
from agent.conversations.ConversationRepository import (  # noqa: E402
    ConversationConflictError,
    ConversationRepository,
)
if PYDANTIC_AI_AVAILABLE:
    from agent.runtime.ConversationRunner import PydanticConversationRunner
    from agent.tools.AsyncAttachmentToolset import (  # noqa: E402
        buildAsyncAttachmentToolset,
    )
from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402
from agent.runtime.StreamEvents import (  # noqa: E402
    AssistantDeltaEvent,
    ApprovalExpiredEvent,
    ApprovalRequiredEvent,
    ImageEvent,
    StatusEvent,
)
from agent.attachments.Attachment import imageRefsFromToolMetadata  # noqa: E402
from agent.approval.InteractionBroker import InteractionBroker  # noqa: E402
from agent.approval.PermissionPolicy import PermissionPolicy  # noqa: E402
from agent.approval.PermissionsConfig import PermissionsConfig  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402
from agent.workflows.WorkflowRegistry import WorkflowRegistry  # noqa: E402
if PYDANTIC_AI_AVAILABLE:
    class _ExplodingModel(TestModel):
        """Model whose requests always fail, simulating a provider 401."""

        def __init__(self, error_text: str) -> None:
            super().__init__(custom_output_text="")
            self._error_text = error_text

        async def request(self, *args: object, **kwargs: object):
            raise RuntimeError(self._error_text)

        def request_stream(self, *args: object, **kwargs: object):
            raise RuntimeError(self._error_text)

    class _RecordingTestModel(TestModel):
        """TestModel that records retry-prompt texts (e.g. denial reasons)."""

        def __init__(self, **kwargs: object) -> None:
            super().__init__(**kwargs)
            self.seen_retry_texts: list[str] = []

        @asynccontextmanager
        async def request_stream(self, messages, *args: object, **kwargs: object):
            for message in messages:
                if getattr(message, "kind", "") != "request":
                    continue
                for part in getattr(message, "parts", []):
                    kind = getattr(part, "part_kind", "")
                    if kind == "retry-prompt":
                        self.seen_retry_texts.append(str(part.model_response()))
                    elif kind == "tool-return":
                        self.seen_retry_texts.append(str(part.model_response_str()))
            async with super().request_stream(messages, *args, **kwargs) as stream:
                yield stream

@unittest.skipUnless(
    PYDANTIC_AI_AVAILABLE,
    "install pydantic-ai-slim in the active interpreter",
)
class PydanticConversationRunnerTest(unittest.IsolatedAsyncioTestCase):







    def test_only_image_metadata_yields_cards(self) -> None:
        self.assertEqual(imageRefsFromToolMetadata(None), [])
        self.assertEqual(imageRefsFromToolMetadata({"images": "att-1"}), [])
        self.assertEqual(
            imageRefsFromToolMetadata({"images": [{"attachment_id": "a"}]}), []
        )
        self.assertEqual(
            imageRefsFromToolMetadata({
                "images": [{"attachment_id": "a", "mime_type": "application/pdf"}],
            }),
            [],
        )
        self.assertEqual(
            imageRefsFromToolMetadata({
                "images": [{"attachment_id": "a", "mime_type": "image/png"}],
            }),
            [{"attachment_id": "a", "filename": "a", "mime_type": "image/png",
              "size": 0}],
        )









@unittest.skipUnless(
    PYDANTIC_AI_AVAILABLE,
    "install pydantic-ai-slim in the active interpreter",
)
class AttachmentToolImageNoteTest(unittest.IsolatedAsyncioTestCase):
    """read_attachment must not point image attachments at Session-only tools."""

    def _ctx(self, service: mock.Mock) -> RunContext:
        return RunContext(
            deps=PydanticRunDeps(
                owner_id="chat-1", owner_type="chat", owner=None,
                attachment_service=service,
            ),
            model=None, usage=None,
        )

    async def _read(self, attachment: Attachment, content: bytes) -> str:
        service = mock.Mock()
        service.get.return_value = attachment
        service.loadContent.return_value = content
        toolset = buildAsyncAttachmentToolset(include_workspace_writes=False)
        read_attachment = toolset.tools["read_attachment"].function
        return await read_attachment(
            self._ctx(service), attachment_id=attachment.attachment_id
        )

    async def test_image_points_to_injection_not_workspace(self) -> None:
        result = await self._read(
            Attachment("a1", "shuiyuan_avatar_jet.png", "image/png", 12, SOURCE_FORUM_AVATAR),
            b"\x89PNG\r\n\x1a\nfake",
        )
        self.assertIn("injected", result)
        self.assertNotIn("copy_attachment_to_workspace", result)
        self.assertNotIn("read_file", result)

    async def test_plain_binary_keeps_workspace_guidance(self) -> None:
        result = await self._read(
            Attachment("a2", "blob.bin", "application/octet-stream", 4, "web_upload"),
            b"\x00\x01\x02\x03",
        )
        self.assertIn("copy_attachment_to_workspace", result)






if __name__ == "__main__":
    unittest.main(verbosity=2)
