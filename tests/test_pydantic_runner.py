"""Phase 4 migration runner tests against PydanticAI TestModel."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

try:
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.toolsets import FunctionToolset
except ImportError:  # pragma: no cover - active interpreter dependent
    PYDANTIC_AI_AVAILABLE = False
else:
    PYDANTIC_AI_AVAILABLE = True

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.chats.ChatManager import ChatManager  # noqa: E402
from agent.chats.ChatStore import ChatStore  # noqa: E402
from agent.conversations.Conversation import ConversationRecord  # noqa: E402
from agent.conversations.ConversationRepository import ConversationRepository  # noqa: E402
if PYDANTIC_AI_AVAILABLE:
    from agent.runtime.ConversationRunner import (  # noqa: E402
        PydanticConversationRunner,
    )
from agent.runtime.Messages import (  # noqa: E402
    AssistantMessage,
    SystemMessage,
    ToolCallMessage,
    UserMessage,
)
from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402
from agent.runtime.StreamEvents import (  # noqa: E402
    AssistantDeltaEvent,
    ApprovalRequiredEvent,
    StatusEvent,
)
from agent.approval.InteractionBroker import InteractionBroker  # noqa: E402
from agent.approval.PermissionPolicy import PermissionPolicy  # noqa: E402
from agent.approval.PermissionsConfig import PermissionsConfig  # noqa: E402
from agent.sessions.SessionManager import SessionManager  # noqa: E402
from agent.sessions.SessionStore import SessionStore  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402
from agent.workflows.WorkflowRegistry import WorkflowRegistry  # noqa: E402
@unittest.skipUnless(
    PYDANTIC_AI_AVAILABLE,
    "install pydantic-ai-slim in the active interpreter",
)
class PydanticConversationRunnerTest(unittest.IsolatedAsyncioTestCase):
    async def test_chat_keeps_campus_tools_direct_and_adds_culture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new("Chat harness")
            model = TestModel(custom_output_text="done", call_tools=[])
            runner = PydanticConversationRunner(
                session_manager=None,
                chat_manager=manager,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[SystemMessage(content="sys")])
                ),
                interaction_broker=InteractionBroker(),
                workflow_registry=WorkflowRegistry(),
                canvas_client=object(),
                shuiyuan_client=object(),
                web_search_client=object(),
                model_resolver=lambda _owner: model,
            )

            await runner.runStream("chat", chat.chatId, "search campus information")

            params = model.last_model_request_parameters
            assert params is not None
            names = {tool.name for tool in params.function_tools or []}
            self.assertIn("read_shuiyuan_culture", names)
            self.assertIn("search_shuiyuan", names)
            self.assertIn("run_workflow", names)
            self.assertIn("canvas_list_courses", names)
            self.assertIn("web_search", names)
            self.assertNotIn("canvas_submit_assignment", names)
            self.assertNotIn("read_attachment", names)
            self.assertNotIn("search_tools", names)

    async def test_runner_deps_carry_sjtu_clients(self) -> None:
        """runStream must pass the SJTU clients into PydanticRunDeps.

        Regression: the tools were advertised but every call returned "未配置"
        because deps.jcourse_client defaulted to None.
        """
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new("t")
            model = TestModel(custom_output_text="done", call_tools=[])
            fake_jc = object()
            runner = PydanticConversationRunner(
                session_manager=None,
                chat_manager=manager,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[SystemMessage(content="sys")])
                ),
                interaction_broker=InteractionBroker(),
                jcourse_client=fake_jc,
                jwxt_client=None,
                icourse_client=None,
                mysjtu_browser=None,
                model_resolver=lambda _owner: model,
            )
            with mock.patch("agent.runtime.ConversationRunner.PydanticRunDeps") as patched:
                patched.return_value = PydanticRunDeps(
                    owner_id=chat.chatId, owner_type="chat", owner=None
                )
                await runner.runStream("chat", chat.chatId, "hi")
            call_kwargs = patched.call_args.kwargs
            self.assertIs(call_kwargs["jcourse_client"], fake_jc)
            self.assertIn("jwxt_client", call_kwargs)
            self.assertIn("icourse_client", call_kwargs)
            self.assertIn("mysjtu_browser", call_kwargs)
            self.assertIn("web_search_client", call_kwargs)

    async def test_session_defers_optional_campus_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sessions = SessionManager(SessionStore(Path(tmp) / "sessions"))
            session = sessions.new(tmp, "Session harness")
            workspace = WorkspaceManager()
            workspace.bindWorkspace(session.sessionId, tmp)
            model = TestModel(custom_output_text="done", call_tools=[])
            runner = PydanticConversationRunner(
                session_manager=sessions,
                chat_manager=None,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[SystemMessage(content="sys")])
                ),
                workspace_manager=workspace,
                workflow_registry=WorkflowRegistry(),
                canvas_client=object(),
                shuiyuan_client=object(),
                web_search_client=object(),
                model_resolver=lambda _owner: model,
            )

            await runner.runStream("session", session.sessionId, "inspect the repository")

            params = model.last_model_request_parameters
            assert params is not None
            definitions = {tool.name: tool for tool in params.function_tools or []}
            self.assertIn("read_file", definitions)
            self.assertIn("search_tools", definitions)
            self.assertTrue(definitions["canvas_list_courses"].defer_loading)
            self.assertTrue(definitions["search_shuiyuan"].defer_loading)
            self.assertTrue(definitions["web_search"].defer_loading)
            self.assertFalse(definitions["read_file"].defer_loading)
            self.assertNotIn("read_attachment", definitions)
            self.assertNotIn("copy_attachment_to_workspace", definitions)

    async def test_chat_streams_and_persists_pydantic_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new("Pydantic runner")
            chat.conversation.addMessage(SystemMessage(content="old context"))
            manager.save(chat.chatId)
            toolset = FunctionToolset()

            @toolset.tool_plain
            def echo(text: str) -> str:
                return text

            events = []
            runner = PydanticConversationRunner(
                session_manager=mock.Mock(),
                chat_manager=manager,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[
                        SystemMessage(content="system instructions")
                    ])
                ),
                extra_toolsets=[toolset],
                model_resolver=lambda _owner: TestModel(
                    custom_output_text="hello from pydantic"
                ),
            )

            reply = await runner.runStream(
                "chat",
                chat.chatId,
                "hello",
                events.append,
                allowed_tool_names=frozenset({"echo"}),
            )

            self.assertEqual(reply, "hello from pydantic")
            self.assertTrue(any(isinstance(e, AssistantDeltaEvent) for e in events))
            self.assertTrue(any(isinstance(e, StatusEvent) for e in events))
            loaded = manager.loadOrGet(chat.chatId)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            contents = [
                message.content
                for message in loaded.conversation.getMessages()
                if isinstance(message, AssistantMessage)
            ]
            self.assertIn("hello from pydantic", contents)

    async def test_repository_backed_owner_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repository = ConversationRepository(Path(tmp) / "sjtuclaw.db")
            await repository.initialize()
            record = ConversationRecord(
                owner_type="chat",
                owner_id="chat-repository",
                title="Repository runner",
            )
            await repository.create(record)
            runner = PydanticConversationRunner(
                session_manager=None,
                chat_manager=None,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[
                        SystemMessage(content="repository instructions")
                    ])
                ),
                repository=repository,
                model_resolver=lambda _owner: TestModel(
                    custom_output_text="persisted"
                ),
            )

            result = await runner.runStream(
                "chat",
                "chat-repository",
                "hello",
            )
            self.assertEqual(result, "persisted")
            loaded = await repository.get("chat", "chat-repository")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.version, 1)
            self.assertGreaterEqual(len(loaded.history), 2)

    async def test_abort_wakes_deferred_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ChatManager(ChatStore(Path(tmp)))
            chat = manager.new("Approval runner")
            toolset = FunctionToolset()

            @toolset.tool_plain(requires_approval=True)
            def echo(text: str) -> str:
                return text

            broker = InteractionBroker()
            events = []
            runner = PydanticConversationRunner(
                session_manager=None,
                chat_manager=manager,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[SystemMessage(content="sys")])
                ),
                extra_toolsets=[toolset],
                interaction_broker=broker,
                permission_policy=PermissionPolicy(PermissionsConfig()),
                model_resolver=lambda _owner: TestModel(call_tools=["echo"]),
            )
            task = asyncio.create_task(runner.runStream(
                "chat",
                chat.chatId,
                "run protected",
                events.append,
                allowed_tool_names=frozenset({"echo"}),
            ))
            for _ in range(100):
                if any(isinstance(event, ApprovalRequiredEvent) for event in events):
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(any(isinstance(event, ApprovalRequiredEvent) for event in events))
            self.assertTrue(await runner.abortAndWait("chat", chat.chatId))
            self.assertEqual(await asyncio.wait_for(task, timeout=2), "(aborted)")
            self.assertEqual(await broker.pending(), [])
            loaded = manager.loadOrGet(chat.chatId)
            assert loaded is not None
            messages = loaded.conversation.getMessages()
            self.assertTrue(any(isinstance(message, UserMessage) for message in messages))
            self.assertTrue(any(isinstance(message, ToolCallMessage) for message in messages))

    async def test_typed_workspace_write_uses_deferred_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_manager = SessionManager(SessionStore(Path(tmp) / "sessions"))
            session = session_manager.new(tmp, "Typed workspace")
            workspace_manager = WorkspaceManager()
            workspace_manager.bindWorkspace(session.sessionId, tmp)
            broker = InteractionBroker()
            events = []
            runner = PydanticConversationRunner(
                session_manager=session_manager,
                chat_manager=None,
                context_builder=mock.Mock(
                    build=mock.Mock(return_value=[SystemMessage(content="sys")])
                ),
                workspace_manager=workspace_manager,
                interaction_broker=broker,
                permission_policy=PermissionPolicy(PermissionsConfig()),
                model_resolver=lambda _owner: TestModel(call_tools=["create_file"]),
            )
            task = asyncio.create_task(runner.runStream(
                "session",
                session.sessionId,
                "create a file",
                events.append,
            ))
            for _ in range(100):
                if any(isinstance(event, ApprovalRequiredEvent) for event in events):
                    break
                await asyncio.sleep(0.01)
            approval = next(
                event for event in events if isinstance(event, ApprovalRequiredEvent)
            )
            self.assertEqual(approval.tool_name, "create_file")
            self.assertTrue(await broker.resolve(approval.approval_id, {"approved": True}))
            result = await asyncio.wait_for(task, timeout=2)
            self.assertIn("create_file", result)
            self.assertTrue((Path(tmp) / "a").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
