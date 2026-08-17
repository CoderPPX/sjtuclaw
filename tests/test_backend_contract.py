"""Phase 0 characterization tests for the public backend contract.

These tests intentionally do not import PydanticAI or change production code.
They freeze the REST/SSE/message projection that the replacement backend must
continue to provide.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.chats.ChatManager import ChatManager  # noqa: E402
from agent.chats.ChatStore import ChatStore  # noqa: E402
from agent.runtime.Messages import (  # noqa: E402
    AssistantMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.runtime.StreamEvents import (  # noqa: E402
    ApprovalAutoApprovedEvent,
    ApprovalRequiredEvent,
    AskUserRequiredEvent,
    AssistantDeltaEvent,
    AssistantDoneEvent,
    ImageEvent,
    StatusEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from gateway.GatewaySchemas import ChatRequest  # noqa: E402
from gateway.GatewayServer import _serializeEvent, createGatewayApp  # noqa: E402
from gateway.SessionRouter import serializeMessage  # noqa: E402


class RequestContractTest(unittest.TestCase):
    def test_chat_request_derives_typed_owner(self) -> None:
        request = ChatRequest(chat_id="chat-1", message="hello")
        self.assertEqual(request.context_type, "chat")
        self.assertEqual(request.ownerId, "chat-1")

        request = ChatRequest(session_id="session-1", message="hello")
        self.assertEqual(request.context_type, "session")
        self.assertEqual(request.ownerId, "session-1")

    def test_chat_request_rejects_ambiguous_owner_and_chat_skill(self) -> None:
        with self.assertRaises(ValueError):
            ChatRequest(
                session_id="session-1",
                chat_id="chat-1",
                message="ambiguous",
            )
        with self.assertRaises(ValueError):
            ChatRequest(
                chat_id="chat-1",
                message="skills are session-only",
                skill="course-report",
            )


class MessageProjectionContractTest(unittest.TestCase):
    def test_public_message_projection_preserves_tool_pairing_fields(self) -> None:
        messages = [
            UserMessage(content="read README"),
            AssistantMessage(content="I will inspect it."),
            ToolCallMessage(
                content="",
                tool_call_id="call-1",
                tool_name="read_file",
                arguments={"path": "README.md"},
            ),
            ToolResultMessage(
                content="",
                tool_call_id="call-1",
                tool_name="read_file",
                result="contents",
                is_error=False,
            ),
        ]

        projected = [serializeMessage(message) for message in messages]

        self.assertEqual(projected[0], {
            "type": "user",
            "role": "user",
            "content": "read README",
        })
        self.assertEqual(projected[1]["type"], "assistant")
        self.assertEqual(projected[2], {
            "type": "tool_call",
            "role": "assistant",
            "content": "",
            "tool_name": "read_file",
            "arguments": {"path": "README.md"},
            "tool_call_id": "call-1",
        })
        self.assertEqual(projected[3], {
            "type": "tool_result",
            "role": "tool",
            "content": "contents",
            "tool_name": "read_file",
            "result": "contents",
            "is_error": False,
            "tool_call_id": "call-1",
        })


class RuntimeEventSerializationContractTest(unittest.TestCase):
    def test_all_existing_runtime_events_have_stable_sse_payloads(self) -> None:
        events = [
            (AssistantDeltaEvent(text="片段"), {"type": "text", "text": "片段"}),
            (AssistantDoneEvent(text="完整"), {"type": "done", "full_text": "完整"}),
            (
                ToolCallEvent(
                    tool_call_id="call-1",
                    tool_name="read_file",
                    arguments={"path": "README.md"},
                ),
                {
                    "type": "tool_call",
                    "tool_call_id": "call-1",
                    "tool_name": "read_file",
                    "arguments": {"path": "README.md"},
                },
            ),
            (
                ToolResultEvent(
                    tool_call_id="call-1",
                    tool_name="read_file",
                    result="ok",
                    is_error=True,
                ),
                {
                    "type": "tool_result",
                    "tool_call_id": "call-1",
                    "tool_name": "read_file",
                    "result": "ok",
                    "is_error": True,
                },
            ),
            (StatusEvent(status="Calling Tool"), {"type": "status", "status": "Calling Tool"}),
            (
                ApprovalRequiredEvent(
                    approval_id="approval-1",
                    tool_name="run_command",
                    arguments={"command": "git status"},
                    risk_hint="shell command",
                ),
                {
                    "type": "approval_required",
                    "approval_id": "approval-1",
                    "tool_name": "run_command",
                    "arguments": {"command": "git status"},
                    "risk_hint": "shell command",
                },
            ),
            (
                ApprovalAutoApprovedEvent(
                    approval_id="approval-2",
                    tool_name="create_file",
                    arguments={"path": "x.txt"},
                    reason="mode: full",
                ),
                {
                    "type": "approval_auto_approved",
                    "approval_id": "approval-2",
                    "tool_name": "create_file",
                    "arguments": {"path": "x.txt"},
                    "reason": "mode: full",
                },
            ),
            (
                ImageEvent(
                    attachment_id="attachment-1",
                    filename="generated.png",
                    mime_type="image/png",
                ),
                {
                    "type": "image",
                    "attachment_id": "attachment-1",
                    "filename": "generated.png",
                    "mime_type": "image/png",
                },
            ),
            (
                AskUserRequiredEvent(
                    ask_id="ask-1",
                    tool_call_id="call-2",
                    question="继续吗？",
                    options=["继续", "停止"],
                    allow_chat=True,
                ),
                {
                    "type": "ask_user",
                    "ask_id": "ask-1",
                    "tool_call_id": "call-2",
                    "question": "继续吗？",
                    "options": ["继续", "停止"],
                    "allow_chat": True,
                },
            ),
        ]

        for event, expected in events:
            with self.subTest(event=type(event).__name__):
                self.assertEqual(_serializeEvent(event), expected)
                json.dumps(_serializeEvent(event), ensure_ascii=False)


class GatewaySseContractTest(unittest.TestCase):
    def test_stream_endpoint_emits_utf8_sse_frames_and_terminal_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chat_manager = ChatManager(ChatStore(Path(tmp)))
            chat = chat_manager.new("SSE contract")
            runtime = mock.Mock()
            class _Runner:
                async def runStream(self, _owner_type, _owner_id, _message, on_event=None, **_kwargs):
                    if on_event is not None:
                        on_event(AssistantDeltaEvent(text="你好"))
                        on_event(AssistantDoneEvent(text="你好"))
                    return "你好"

                def abort(self, _owner_type, _owner_id):
                    return True

                def isBusy(self, _owner_type, _owner_id):
                    return False

            runner = _Runner()
            app = createGatewayApp(
                mock.Mock(),
                runtime,
                chat_manager=chat_manager,
                pydantic_runner=runner,
            )

            response = TestClient(app).post(
                "/chat/stream",
                json={"chat_id": chat.chatId, "message": "hello", "stream": True},
            )

            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers["content-type"])
            frames = [
                line.removeprefix("data: ")
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            self.assertEqual(
                [json.loads(frame)["type"] for frame in frames],
                ["text", "done"],
            )
            self.assertEqual(json.loads(frames[0])["text"], "你好")
            self.assertEqual(json.loads(frames[1])["full_text"], "你好")


if __name__ == "__main__":
    unittest.main(verbosity=2)
