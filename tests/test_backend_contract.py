"""Phase 0 characterization tests for the public backend contract.

These tests intentionally do not import PydanticAI or change production code.
They freeze the REST/SSE/message projection that the replacement backend must
continue to provide.
"""

from __future__ import annotations

import asyncio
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

from agent.runtime.StreamEvents import (  # noqa: E402
    ApprovalAutoApprovedEvent,
    ApprovalExpiredEvent,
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
from gateway.GatewayServer import (  # noqa: E402
    _serializeEvent, _stopAbandonedRun, createGatewayApp,
)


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
                ApprovalExpiredEvent(
                    approval_id="approval-1",
                    tool_name="run_command",
                    timeout_seconds=300,
                ),
                {
                    "type": "approval_expired",
                    "approval_id": "approval-1",
                    "tool_name": "run_command",
                    "timeout_seconds": 300,
                },
            ),
            (
                ApprovalAutoApprovedEvent(
                    approval_id="approval-2",
                    tool_name="write_file",
                    arguments={"path": "x.txt"},
                    reason="mode: full",
                ),
                {
                    "type": "approval_auto_approved",
                    "approval_id": "approval-2",
                    "tool_name": "write_file",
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


class AbandonedRunTest(unittest.IsolatedAsyncioTestCase):
    """A stream the client walked away from must not keep running."""

    @staticmethod
    async def _sleepingTask():
        started = asyncio.Event()
        task = asyncio.create_task(AbandonedRunTest._sleep(started))
        await started.wait()
        return task

    @staticmethod
    async def _sleep(started: asyncio.Event) -> None:
        started.set()
        await asyncio.sleep(30)

    async def test_a_registered_run_is_aborted_by_exact_handle(self) -> None:
        runner = mock.Mock(abort=mock.Mock(return_value=True))
        task = await self._sleepingTask()
        try:
            handle = object()
            self.assertTrue(_stopAbandonedRun(runner, task, handle))
            runner.cancelHandle.assert_called_once_with(handle)
            runner.abort.assert_not_called()
            self.assertFalse(task.cancelled())
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_an_unregistered_run_is_cancelled_directly(self) -> None:
        # Still loading its owner, so nothing is registered under that key and
        # abort-by-owner finds nothing to stop.
        runner = mock.Mock(abort=mock.Mock(return_value=False))
        task = await self._sleepingTask()
        self.assertTrue(_stopAbandonedRun(runner, task))
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(task.cancelled())

    async def test_a_finished_run_is_left_alone(self) -> None:
        runner = mock.Mock(abort=mock.Mock(return_value=False))
        task = asyncio.create_task(asyncio.sleep(0))
        await task
        self.assertFalse(_stopAbandonedRun(runner, task))
        runner.abort.assert_not_called()




if __name__ == "__main__":
    unittest.main(verbosity=2)
