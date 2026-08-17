"""Repository-backed Gateway and Pydantic runner wiring tests."""

from __future__ import annotations

import asyncio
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
from agent.chats.Chat import Chat  # noqa: E402
from agent.conversations.Conversation import ConversationRecord  # noqa: E402
from agent.conversations.ConversationRepository import ConversationRepository  # noqa: E402
from agent.runtime.StreamEvents import AssistantDeltaEvent, AssistantDoneEvent  # noqa: E402
from agent.sessions.SessionManager import SessionManager  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from agent.sessions.SessionStore import SessionStore  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402
from gateway.ChatRouter import createChatRouter  # noqa: E402
from gateway.SessionRouter import createSessionRouter  # noqa: E402


class _FakePydanticRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.aborted: list[tuple[str, str]] = []
        self.busy: set[tuple[str, str]] = set()

    def isBusy(self, owner_type: str, owner_id: str) -> bool:
        return (owner_type, owner_id) in self.busy

    def abort(self, owner_type: str, owner_id: str) -> bool:
        self.aborted.append((owner_type, owner_id))
        return True

    async def runStream(self, owner_type, owner_id, message, on_event=None, **_kwargs):
        self.calls.append((owner_type, owner_id, message))
        if on_event is not None:
            on_event(AssistantDeltaEvent(text="new"))
            on_event(AssistantDoneEvent(text="new"))
        return "new"


class RepositoryGatewayTest(unittest.TestCase):
    def test_repository_session_and_chat_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repository = ConversationRepository(root / "sjtuclaw.db")
            repository.initializeSync()
            session_manager = SessionManager(SessionStore(root / "legacy-sessions"))
            chat_manager = ChatManager(ChatStore(root / "legacy-chats"))
            workspace_manager = WorkspaceManager()
            runner = _FakePydanticRunner()
            app = mock.Mock()

            from fastapi import FastAPI

            app = FastAPI()
            app.include_router(createSessionRouter(
                session_manager,
                workspace_manager,
                repository=repository,
                pydantic_runner=runner,
            ))
            app.include_router(createChatRouter(
                chat_manager,
                repository=repository,
                pydantic_runner=runner,
            ))
            client = TestClient(app)

            created_session = client.post(
                "/sessions",
                json={"workspace": tmp, "title": "Repo Session"},
            )
            self.assertEqual(created_session.status_code, 200)
            session_id = created_session.json()["session_id"]
            self.assertEqual(client.get("/sessions").json()[0]["title"], "Repo Session")
            self.assertEqual(client.patch(
                f"/sessions/{session_id}",
                json={"title": "Renamed Session"},
            ).status_code, 200)
            self.assertEqual(client.delete(f"/sessions/{session_id}").status_code, 200)

            created_chat = client.post("/chats", json={"title": "Repo Chat"})
            self.assertEqual(created_chat.status_code, 200)
            chat_id = created_chat.json()["chat_id"]
            self.assertEqual(client.get(f"/chats/{chat_id}").status_code, 200)
            self.assertEqual(client.delete(f"/chats/{chat_id}").status_code, 200)

    def test_repository_delete_does_not_resurrect_legacy_conversations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_sessions = root / "legacy-sessions"
            legacy_chats = root / "legacy-chats"
            session_store = SessionStore(legacy_sessions)
            chat_store = ChatStore(legacy_chats)
            session_id = "legacy-session"
            chat_id = "legacy-chat"
            session_store.save(Session(
                session_id=session_id,
                title="legacy session",
                workspace_path=tmp,
            ))
            chat_store.save(Chat(chat_id=chat_id, title="legacy chat"))

            repository = ConversationRepository(root / "sjtuclaw.db")
            repository.initializeSync()
            repository.createSync(ConversationRecord(
                owner_type="session",
                owner_id=session_id,
                title="legacy session",
                workspace_path=tmp,
            ))
            repository.createSync(ConversationRecord(
                owner_type="chat",
                owner_id=chat_id,
                title="legacy chat",
            ))
            session_manager = SessionManager(session_store, repository=repository)
            chat_manager = ChatManager(chat_store, repository=repository)
            from fastapi import FastAPI
            app = FastAPI()
            app.include_router(createSessionRouter(
                session_manager, repository=repository,
            ))
            app.include_router(createChatRouter(
                chat_manager, repository=repository,
            ))
            client = TestClient(app)

            self.assertEqual(client.delete(f"/sessions/{session_id}").status_code, 200)
            self.assertEqual(client.delete(f"/chats/{chat_id}").status_code, 200)
            self.assertFalse((legacy_sessions / f"{session_id}.json").exists())
            self.assertFalse((legacy_chats / f"{chat_id}.json").exists())

            restarted = ConversationRepository(root / "sjtuclaw.db")
            restarted.initializeSync()
            imported, skipped = restarted.migrateLegacyTreeSync(
                legacy_sessions, legacy_chats,
            )
            self.assertEqual(imported, 0)
            self.assertEqual(restarted.getSync("session", session_id), None)
            self.assertEqual(restarted.getSync("chat", chat_id), None)

    def test_repository_tombstone_blocks_legacy_reimport_if_cleanup_is_interrupted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_chats = root / "legacy-chats"
            store = ChatStore(legacy_chats)
            chat_id = "interrupted-delete"
            store.save(Chat(chat_id=chat_id, title="old"))
            repository = ConversationRepository(root / "sjtuclaw.db")
            repository.initializeSync()
            repository.createSync(ConversationRecord(
                owner_type="chat", owner_id=chat_id, title="old",
            ))
            self.assertTrue(repository.deleteSync("chat", chat_id))

            restarted = ConversationRepository(root / "sjtuclaw.db")
            restarted.initializeSync()
            imported, _ = restarted.migrateLegacyTreeSync(None, legacy_chats)
            self.assertEqual(imported, 0)
            self.assertIsNone(restarted.getSync("chat", chat_id))

    def test_gateway_uses_async_pydantic_runner_when_wired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repository = ConversationRepository(root / "sjtuclaw.db")
            repository.initializeSync()
            record = __import__(
                "agent.conversations.Conversation",
                fromlist=["ConversationRecord"],
            ).ConversationRecord(
                owner_type="chat",
                owner_id="chat-1",
                title="wired",
            )
            asyncio.run(repository.create(record))
            chat_manager = ChatManager(ChatStore(root / "legacy-chats"))
            runner = _FakePydanticRunner()
            runtime = mock.Mock()
            app = createGatewayApp(
                SessionManager(SessionStore(root / "legacy-sessions")),
                runtime,
                chat_manager=chat_manager,
                pydantic_runner=runner,
                conversation_repository=repository,
            )
            client = TestClient(app)
            response = client.post(
                "/chat",
                json={"chat_id": "chat-1", "message": "hello"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["assistant_message"], "new")
            self.assertEqual(runner.calls, [("chat", "chat-1", "hello")])
            runtime.runChat.assert_not_called()

            streamed = client.post(
                "/chat/stream",
                json={"chat_id": "chat-1", "message": "stream", "stream": True},
            )
            self.assertEqual(streamed.status_code, 200)
            self.assertIn('"type": "text"', streamed.text)
            self.assertIn('"type": "done"', streamed.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
