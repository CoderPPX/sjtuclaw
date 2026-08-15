"""ask_user tool: AskManager state machine, tool definition, Gateway routes,
and the AgentRuntime suspend/answer/resume integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.ask.AskManager import AskManager  # noqa: E402
from agent.ask.AskRequest import AskRequest  # noqa: E402
from agent.chats.ChatManager import ChatManager  # noqa: E402
from agent.chats.ChatStore import ChatStore  # noqa: E402
from agent.runtime.AgentRuntime import AgentRuntime  # noqa: E402
from agent.runtime.ChatResponse import ChatResponse, StreamDelta  # noqa: E402
from agent.runtime.StreamEvents import AskUserRequiredEvent  # noqa: E402
from agent.tools.AskUserTool import AskUserTool  # noqa: E402
from agent.tools.Tool import Tool  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, ToolDefinition  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402
from agent.tools.ToolResult import ToolResult  # noqa: E402
from gateway.AskRouter import createAskRouter  # noqa: E402


class _ContextBuilder:
    def presentNewAttachments(self, context) -> None:
        return None

    def attachmentService(self):
        return None

    def build(self, context, include_skills: bool = True):
        return context.conversation.getMessages()


class _Compaction:
    def compactIfNeeded(self, context, messages, tool_definitions=None) -> None:
        return None


class _RuntimeConfig:
    maxToolCallsPerTurn = 5


class _AskLLM:
    """First turn asks the user; second turn answers using the tool result."""

    def __init__(self, question: str, options: list[str]) -> None:
        self.question = question
        self.options = options
        self.calls = 0
        self.tool_results: list[str] = []

    def chatStream(self, messages, definitions):
        self.calls += 1
        if self.calls == 1:
            yield StreamDelta(
                type="tool_call",
                tool_call_id="tc-ask",
                tool_name="ask_user",
                arguments={"question": self.question, "options": self.options},
            )
            yield StreamDelta(type="done", stop_reason="tool_use")
            return
        for message in messages:
            # ToolCallMessage also carries toolName=ask_user but an empty result.
            result = str(getattr(message, "result", "") or "")
            if getattr(message, "toolName", None) == "ask_user" and result:
                self.tool_results.append(result)
        answer = self.tool_results[-1] if self.tool_results else "?"
        yield StreamDelta(type="text", text=f"done answer={answer}")
        yield StreamDelta(type="done", stop_reason="end_turn")


class AskManagerTest(unittest.TestCase):
    def test_create_answer_wait_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = AskManager(root=Path(tmp) / "asks")
            manager.interactive = False
            ask = manager.createAsk("s1", "tc1", "Which?", ["A", "B"], allow_chat=True)
            self.assertEqual(ask.status, "pending")
            self.assertEqual(ask.question, "Which?")

            holder: dict = {}
            def wait() -> None:
                holder["ask"] = manager.waitForAnswer(ask.askId)
            thread = threading.Thread(target=wait)
            thread.start()
            time.sleep(0.05)  # let the poll park
            answered = manager.answer(ask.askId, "B")
            self.assertIsNotNone(answered)
            self.assertEqual(answered.status, "answered")
            self.assertEqual(answered.answer, "B")
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(holder["ask"].status, "answered")

    def test_exclusive_options_reject_free_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = AskManager(root=Path(tmp) / "asks")
            manager.interactive = False
            ask = manager.createAsk("s1", "tc1", "Which?", ["A", "B"], allow_chat=False)
            with self.assertRaises(ValueError):
                manager.answer(ask.askId, "free text")
            # numeric input maps to the option
            answered = manager.answer(ask.askId, "2")
            self.assertEqual(answered.answer, "B")
            # allow_chat lets free text through
            chatty = manager.createAsk("s1", "tc2", "Which?", ["A", "B"], allow_chat=True)
            self.assertEqual(manager.answer(chatty.askId, "my own words").answer, "my own words")

    def test_pending_asks_expire(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = AskManager(timeout_seconds=300, root=Path(tmp) / "asks")
            manager.interactive = False
            old = datetime.now(timezone.utc) - timedelta(seconds=99999)
            ask = AskRequest("s1", "tc1", "Q", created_at=old)
            manager._store.save(ask)  # noqa: SLF001 - test-only
            self.assertEqual(manager.expireDue(), 1)
            self.assertEqual(manager.get(ask.askId).status, "expired")


class AskUserToolTest(unittest.TestCase):
    def test_definition(self) -> None:
        tool = AskUserTool(AskManager())
        definition = tool.definition
        self.assertEqual(definition.name, "ask_user")
        self.assertEqual(definition.safetyLevel, SAFETY_READ_ONLY)
        self.assertIn("ask_user", definition.capabilities)
        self.assertIn("question", definition.parameters["properties"])
        self.assertIn("options", definition.parameters["properties"])
        self.assertIn("allow_chat", definition.parameters["properties"])


class AskRouterTest(unittest.TestCase):
    def test_answer_route_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = AskManager(root=Path(tmp) / "asks")
            manager.interactive = False
            app = FastAPI()
            app.include_router(createAskRouter(manager))
            client = TestClient(app)

            exclusive = manager.createAsk("s1", "tc1", "Which?", ["A", "B"], allow_chat=False)
            self.assertEqual(
                client.post(f"/asks/{exclusive.askId}/answer", json={"answer": "B"}).status_code, 200,
            )
            self.assertEqual(manager.get(exclusive.askId).status, "answered")

            invalid = manager.createAsk("s1", "tc2", "Which?", ["A", "B"], allow_chat=False)
            self.assertEqual(
                client.post(f"/asks/{invalid.askId}/answer", json={"answer": "zzz"}).status_code, 400,
            )

            chatty = manager.createAsk("s1", "tc3", "Which?", ["A", "B"], allow_chat=True)
            response = client.post(f"/asks/{chatty.askId}/answer", json={"answer": "free"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["answer"], "free")

            self.assertEqual(client.post("/asks/nope/answer", json={"answer": "x"}).status_code, 404)


class AskUserRuntimeTest(unittest.TestCase):
    def _runtime(self, chat_manager, llm, registry, ask_manager) -> AgentRuntime:
        return AgentRuntime(
            session_manager=None,
            chat_manager=chat_manager,
            llm_client=llm,
            context_builder=_ContextBuilder(),
            compaction_manager=_Compaction(),
            tool_registry=registry,
            tool_executor=ToolExecutor(registry),
            runtime_config=_RuntimeConfig(),
            approval_manager=ApprovalManager(),
            ask_manager=ask_manager,
        )

    def test_ask_user_suspends_and_resumes_with_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new()
            ask_manager = AskManager(root=Path(tmp) / "asks")
            ask_manager.interactive = False
            registry = ToolRegistry()
            registry.register(AskUserTool(ask_manager))
            llm = _AskLLM("Which option?", ["A", "B"])
            runtime = self._runtime(manager, llm, registry, ask_manager)

            events: list = []
            holder: dict = {}

            def run() -> None:
                try:
                    holder["text"] = runtime.runChatStream(chat.chatId, "hello", events.append)
                except Exception as exc:  # noqa: BLE001 - surfaced for the assertion
                    holder["error"] = exc

            thread = threading.Thread(target=run)
            thread.start()

            deadline = time.time() + 5
            while time.time() < deadline:
                if any(isinstance(event, AskUserRequiredEvent) for event in events):
                    break
                time.sleep(0.02)
            ask_event = next((e for e in events if isinstance(e, AskUserRequiredEvent)), None)
            self.assertIsNotNone(ask_event, "ask_user event never arrived")
            self.assertEqual(ask_event.question, "Which option?")
            self.assertEqual(ask_event.options, ["A", "B"])
            self.assertTrue(thread.is_alive(), "run should be suspended waiting for an answer")

            ask_manager.answer(ask_event.ask_id, "A")

            thread.join(5)
            self.assertFalse(thread.is_alive(), "run did not resume after the answer")
            self.assertNotIn("error", holder)
            self.assertEqual(holder["text"], "done answer=A")
            self.assertEqual(llm.tool_results, ["A"])


if __name__ == "__main__":
    unittest.main()
