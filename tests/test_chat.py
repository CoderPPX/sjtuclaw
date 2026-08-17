"""Workspace-free Chat domain, runtime policy, Gateway, and Pet tests."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.chats.ChatManager import ChatManager  # noqa: E402
from agent.chats.ChatStore import ChatStore  # noqa: E402
from agent.runtime.AgentRuntime import (  # noqa: E402
    AgentRuntime,
    CHAT_ALLOWED_TOOL_NAMES,
)
from agent.runtime.ChatResponse import ChatResponse, StreamDelta  # noqa: E402
from agent.runtime.Messages import AssistantMessage, UserMessage  # noqa: E402
from agent.runtime.StreamEvents import (  # noqa: E402
    ApprovalAutoApprovedEvent,
    ApprovalRequiredEvent,
)
from agent.providers.LLMClient import LLMError  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from agent.sessions.SessionManager import SessionManager  # noqa: E402
from agent.sessions.SessionStore import SessionStore  # noqa: E402
from agent.tools.Tool import Tool  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolDefinition import ToolDefinition  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402
from agent.tools.ToolResult import ToolResult  # noqa: E402
from gateway.ChatRouter import createChatRouter  # noqa: E402
from gateway.GatewaySchemas import ChatRequest  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402


class _Tool(Tool):
    def __init__(self, name: str) -> None:
        self._name = name
        self.ran = False

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(name=self._name)

    def execute(self, tc: ToolCall) -> ToolResult:
        self.ran = True
        return ToolResult(
            tool_call_id=tc.toolCallId,
            tool_name=self._name,
            result="ok",
        )


class _ShellTool(_Tool):
    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(name=self._name, safety_level="shell")


class _ContextBuilder:
    def __init__(self) -> None:
        self.include_skills: list[bool] = []

    def presentNewAttachments(self, context) -> None:
        return None

    def attachmentService(self):
        return None

    def build(self, context, include_skills: bool = True):
        self.include_skills.append(include_skills)
        return context.conversation.getMessages()


class _Compaction:
    def compactIfNeeded(self, context, messages, tool_definitions=None) -> None:
        return None


class _RuntimeConfig:
    maxToolCallsPerTurn = 5


class _LLM:
    def __init__(self, tool_calls: list[ToolCall] | None = None) -> None:
        self._tool_calls = tool_calls or []
        self.definitions: list[list[str]] = []
        self.calls = 0

    def chat(self, messages, definitions):
        self.definitions.append([definition.name for definition in definitions])
        self.calls += 1
        if self.calls == 1 and self._tool_calls:
            return ChatResponse(
                assistant_message="",
                tool_calls=self._tool_calls,
                stop_reason="tool_use",
            )
        return ChatResponse(assistant_message="done")


class _FailLLM:
    def chat(self, messages, definitions):
        raise LLMError("provider details must not be persisted")


class _StreamingToolLLM:
    def __init__(self) -> None:
        self.calls = 0

    def chatStream(self, messages, definitions):
        self.calls += 1
        if self.calls == 1:
            yield StreamDelta(
                type="tool_call",
                tool_call_id="tc-stream",
                tool_name="run_command",
                arguments={"command": "echo hello world"},
            )
            yield StreamDelta(type="done", stop_reason="tool_use")
            return
        yield StreamDelta(type="text", text="done")
        yield StreamDelta(type="done", stop_reason="end_turn")


class _SlowStreamingLLM:
    """Yields many text deltas slowly; proves abort cuts a stream short."""

    def __init__(self, deltas: int = 50, delay: float = 0.02) -> None:
        self.deltas = deltas
        self.delay = delay
        self.yielded = 0

    def chatStream(self, messages, definitions):
        for i in range(self.deltas):
            time.sleep(self.delay)
            self.yielded += 1
            yield StreamDelta(type="text", text=str(i))
        yield StreamDelta(type="done", stop_reason="end_turn")


class _SessionManager:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.saved = 0

    def loadOrGet(self, session_id: str):
        return self.session

    def save(self, session_id: str) -> bool:
        self.saved += 1
        return True


class _WorkspaceManager:
    def __init__(self) -> None:
        self.bound: list[tuple[str, str]] = []

    def ensureBound(self, owner_id: str, path: str) -> None:
        self.bound.append((owner_id, path))


class ChatPersistenceTest(unittest.TestCase):
    def test_roundtrip_has_no_workspace_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp))
            manager = ChatManager(store)
            chat = manager.new("Water talk")
            chat.conversation.addMessage(UserMessage(content="hello"))
            manager.save(chat.chatId)

            raw = json.loads(
                (Path(tmp) / f"{chat.chatId}.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("workspace", raw)
            self.assertNotIn("workspace_path", raw)
            loaded = ChatStore(Path(tmp)).load(chat.chatId)
            self.assertEqual(loaded.chatId, chat.chatId)
            self.assertEqual(loaded.title, "Water talk")
            self.assertEqual(loaded.conversation.getMessages()[0].content, "hello")

    def test_manager_crud_and_cleaner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            cleaner = mock.Mock()
            manager.registerChatCleaner(cleaner)
            chat = manager.new("One")
            self.assertTrue(manager.rename(chat.chatId, "Two"))
            self.assertEqual(manager.loadOrGet(chat.chatId).title, "Two")
            self.assertTrue(manager.delete(chat.chatId))
            cleaner.deleteForSession.assert_called_once_with(chat.chatId)


class ChatRuntimePolicyTest(unittest.TestCase):
    def _runtime(self, chat_manager, llm, registry, workspace=None, context=None):
        return AgentRuntime(
            session_manager=None,
            chat_manager=chat_manager,
            llm_client=llm,
            context_builder=context or _ContextBuilder(),
            compaction_manager=_Compaction(),
            tool_registry=registry,
            tool_executor=ToolExecutor(registry),
            runtime_config=_RuntimeConfig(),
            approval_manager=ApprovalManager(),
            workspace_manager=workspace,
        )

    def test_chat_exposes_attachment_shuiyuan_and_canvas_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new()
            registry = ToolRegistry()
            canvas_reads = (
                "canvas_list_courses",
                "canvas_list_assignments",
                "canvas_get_assignment_detail",
                "canvas_extract_assignment_links",
                "canvas_list_announcements",
                "canvas_list_quizzes",
                "canvas_get_todo",
                "canvas_list_files",
                "canvas_get_course_updates",
            )
            for name in (
                "read_attachment",
                "search_shuiyuan",
                *canvas_reads,
                "canvas_download_file",  # write, workspace-bound -> excluded
                "read_file",
                "create_file",
                "edit_file",
                "run_command",
                "select_skill",
            ):
                registry.register(_Tool(name))
            llm = _LLM()
            context = _ContextBuilder()
            workspace = _WorkspaceManager()
            runtime = self._runtime(
                manager, llm, registry, workspace=workspace, context=context
            )

            self.assertEqual(runtime.runChat(chat.chatId, "hello"), "done")
            self.assertEqual(
                set(llm.definitions[0]),
                {"read_attachment", "search_shuiyuan"} | set(canvas_reads),
            )
            # Workspace-bound tools stay out of Chat.
            self.assertNotIn("canvas_download_file", llm.definitions[0])
            self.assertNotIn("read_file", llm.definitions[0])
            self.assertEqual(workspace.bound, [])
            self.assertTrue(context.include_skills)
            self.assertTrue(all(value is False for value in context.include_skills))

    def test_forged_forbidden_tool_call_is_rejected_before_execution(self) -> None:
        registry = ToolRegistry()
        forbidden = _Tool("read_file")
        registry.register(forbidden)
        runtime = self._runtime(None, _LLM(), registry)
        result = runtime._executeWithApproval(
            "chat-1",
            ToolCall(
                tool_call_id="tc",
                tool_name="read_file",
                arguments={"path": "secret"},
            ),
            None,
            None,
            allowed_tool_names=CHAT_ALLOWED_TOOL_NAMES,
        )
        self.assertTrue(result.isError)
        self.assertIn("not available in Chat", result.result)
        self.assertFalse(forbidden.ran)

    def test_allowed_attachment_tool_executes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new()
            registry = ToolRegistry()
            attachment = _Tool("read_attachment")
            registry.register(attachment)
            llm = _LLM([
                ToolCall(
                    tool_call_id="tc",
                    tool_name="read_attachment",
                    arguments={"attachment_id": "a1"},
                )
            ])
            runtime = self._runtime(manager, llm, registry)
            self.assertEqual(runtime.runChat(chat.chatId, "read it"), "done")
            self.assertTrue(attachment.ran)

    def test_session_still_binds_workspace_and_exposes_all_tools(self) -> None:
        session = Session(session_id="s1", workspace_path="/workspace")
        session_manager = _SessionManager(session)
        workspace = _WorkspaceManager()
        registry = ToolRegistry()
        registry.register(_Tool("read_file"))
        registry.register(_Tool("run_command"))
        llm = _LLM()
        runtime = AgentRuntime(
            session_manager=session_manager,
            llm_client=llm,
            context_builder=_ContextBuilder(),
            compaction_manager=_Compaction(),
            tool_registry=registry,
            tool_executor=ToolExecutor(registry),
            runtime_config=_RuntimeConfig(),
            workspace_manager=workspace,
        )
        runtime.run("s1", "work")
        self.assertEqual(set(llm.definitions[0]), {"read_file", "run_command"})
        self.assertEqual(workspace.bound, [("s1", "/workspace")])

    def test_failed_session_run_persists_terminal_assistant_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            session_manager = SessionManager(store)
            session = session_manager.new(tmp)
            registry = ToolRegistry()
            runtime = AgentRuntime(
                session_manager=session_manager,
                llm_client=_FailLLM(),
                context_builder=_ContextBuilder(),
                compaction_manager=_Compaction(),
                tool_registry=registry,
                tool_executor=ToolExecutor(registry),
                runtime_config=_RuntimeConfig(),
            )

            with self.assertRaisesRegex(LLMError, "provider details"):
                runtime.run(session.sessionId, "hello")

            messages = SessionStore(Path(tmp) / "sessions").load(
                session.sessionId
            ).conversation.getMessages()
            self.assertEqual(len(messages), 2)
            self.assertIsInstance(messages[0], UserMessage)
            self.assertIsInstance(messages[1], AssistantMessage)
            self.assertIn("Generation failed", messages[1].content)
            self.assertNotIn("provider details", messages[1].content)

    def test_streamed_tool_call_uses_context_full_mode_without_prompt(self) -> None:
        session = Session(
            session_id="s1", workspace_path="/workspace", approval_mode="full"
        )
        session_manager = _SessionManager(session)
        registry = ToolRegistry()
        shell = _ShellTool("run_command")
        registry.register(shell)
        approval_manager = ApprovalManager()
        approval_manager.interactive = False
        runtime = AgentRuntime(
            session_manager=session_manager,
            llm_client=_StreamingToolLLM(),
            context_builder=_ContextBuilder(),
            compaction_manager=_Compaction(),
            tool_registry=registry,
            tool_executor=ToolExecutor(registry),
            runtime_config=_RuntimeConfig(),
            approval_manager=approval_manager,
        )
        events = []

        result = runtime.runStream("s1", "run it", events.append)

        self.assertEqual(result, "done")
        self.assertTrue(shell.ran)
        self.assertFalse(any(isinstance(e, ApprovalRequiredEvent) for e in events))
        self.assertTrue(any(isinstance(e, ApprovalAutoApprovedEvent) for e in events))
        # A context-bound run must not mutate the singleton fallback mode.
        self.assertEqual(approval_manager.permissionMode, "ask")

    def test_abort_interrupts_streaming_llm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new()
            registry = ToolRegistry()
            llm = _SlowStreamingLLM(deltas=50, delay=0.02)  # ~1s if fully consumed
            runtime = self._runtime(manager, llm, registry)
            holder: dict = {}

            def run() -> None:
                try:
                    holder["text"] = runtime.runChatStream(chat.chatId, "hello", lambda ev: None)
                except Exception as exc:  # noqa: BLE001
                    holder["error"] = exc

            thread = threading.Thread(target=run)
            thread.start()
            while llm.yielded < 1:
                time.sleep(0.01)
            runtime.abort(chat.chatId)
            started = time.time()
            thread.join(3)
            elapsed = time.time() - started
            self.assertFalse(thread.is_alive(), "run did not exit after streaming abort")
            self.assertNotIn("error", holder)
            self.assertEqual(holder["text"], "(aborted)")
            # The abort must cut the in-flight stream short instead of draining
            # all 50 deltas, so the session lock / isOwnerBusy clears promptly.
            self.assertLess(llm.yielded, 50)
            self.assertLess(elapsed, 1.0)


class ChatGatewayTest(unittest.TestCase):
    def test_chat_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            app = FastAPI()
            app.include_router(createChatRouter(manager))
            client = TestClient(app)

            created = client.post("/chats", json={"title": "Plain talk"})
            self.assertEqual(created.status_code, 200)
            chat_id = created.json()["chat_id"]
            self.assertNotIn("workspace", created.json())
            self.assertEqual(client.get("/chats").json()[0]["chat_id"], chat_id)
            renamed = client.patch(
                f"/chats/{chat_id}", json={"title": "Renamed"}
            )
            self.assertEqual(renamed.json()["title"], "Renamed")
            self.assertEqual(client.delete(f"/chats/{chat_id}").status_code, 200)

    def test_request_requires_one_typed_owner(self) -> None:
        req = ChatRequest(chat_id="c1", message="hi")
        self.assertEqual(req.context_type, "chat")
        self.assertEqual(req.ownerId, "c1")
        with self.assertRaises(ValueError):
            ChatRequest(chat_id="c", session_id="s", message="bad")
        with self.assertRaises(ValueError):
            ChatRequest(chat_id="c", skill="course-report", message="bad")

    def test_gateway_routes_chat_and_abort_to_chat_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new()
            runtime = mock.Mock()
            class _Runner:
                def __init__(self) -> None:
                    self.calls = []
                    self.aborts = []

                async def runStream(self, owner_type, owner_id, message, **_kwargs):
                    self.calls.append((owner_type, owner_id, message))
                    return "hello"

                def abort(self, owner_type, owner_id):
                    self.aborts.append((owner_type, owner_id))
                    return True

                async def abortAndWait(self, owner_type, owner_id):
                    self.aborts.append((owner_type, owner_id))
                    return True

                def isBusy(self, _owner_type, _owner_id):
                    return False

            runner = _Runner()
            app = createGatewayApp(
                _SessionManager(Session(session_id="s", workspace_path="/tmp")),
                runtime,
                chat_manager=manager,
                pydantic_runner=runner,
            )
            client = TestClient(app)
            response = client.post(
                "/chat",
                json={"chat_id": chat.chatId, "message": "hi"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["chat_id"], chat.chatId)
            self.assertEqual(runner.calls, [("chat", chat.chatId, "hi")])

            aborted = client.post(
                "/chat/abort",
                json={"chat_id": chat.chatId, "context_type": "chat"},
            )
            self.assertEqual(aborted.status_code, 200)
            self.assertEqual(runner.aborts, [("chat", chat.chatId)])


class PetChatWorkerTest(unittest.TestCase):
    def test_worker_calls_pydantic_runner(self) -> None:
        from app.pet.PetApp import ChatWorker

        runner = mock.Mock()
        async def run_stream(*_args, **_kwargs):
            return "ok"
        runner.runStream = run_stream
        worker = ChatWorker("chat-1", "hello", runner)
        worker.run()


if __name__ == "__main__":
    unittest.main(verbosity=2)
