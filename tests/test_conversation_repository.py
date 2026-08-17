"""Phase 2 SQLite conversation repository tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

try:
    import pydantic_ai  # noqa: F401
except ImportError:  # pragma: no cover - active interpreter dependent
    PYDANTIC_AI_AVAILABLE = False
else:
    PYDANTIC_AI_AVAILABLE = True

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.conversations.Conversation import ConversationRecord  # noqa: E402
from agent.conversations.ConversationRepository import (  # noqa: E402
    ConversationConflictError,
    ConversationRepository,
)
from agent.conversations.HistoryCodec import legacyMessagesToHistory  # noqa: E402
from agent.runtime.Messages import (  # noqa: E402
    AssistantMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.sessions.Session import Session  # noqa: E402
from agent.sessions.SessionStore import SessionStore  # noqa: E402


@unittest.skipUnless(
    PYDANTIC_AI_AVAILABLE,
    "install pydantic-ai-slim in the active interpreter",
)
class ConversationRepositoryTest(unittest.IsolatedAsyncioTestCase):
    async def test_create_roundtrip_and_cas_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repository = ConversationRepository(Path(tmp) / "sjtuclaw.db")
            await repository.initialize()
            record = ConversationRecord(
                owner_type="session",
                owner_id="session-1",
                title="Repository test",
                workspace_path=str(Path(tmp).resolve()),
            )
            await repository.create(record)

            loaded = await repository.get("session", "session-1")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.version, 0)
            self.assertEqual(loaded.title, "Repository test")

            loaded.history = legacyMessagesToHistory([
                UserMessage(content="hello"),
                AssistantMessage(content="world"),
            ])
            updated = await repository.update(loaded, expected_version=0)
            self.assertEqual(updated.version, 1)

            roundtrip = await repository.get("session", "session-1")
            assert roundtrip is not None
            self.assertEqual(roundtrip.version, 1)
            self.assertEqual(len(roundtrip.history), 2)

            with self.assertRaises(ConversationConflictError):
                await repository.update(loaded, expected_version=0)

    async def test_chat_cannot_have_workspace_and_session_requires_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repository = ConversationRepository(Path(tmp) / "sjtuclaw.db")
            await repository.initialize()
            with self.assertRaises(ValueError):
                ConversationRecord(
                    owner_type="chat",
                    owner_id="chat-1",
                    title="invalid",
                    workspace_path=tmp,
                )
            with self.assertRaises(ValueError):
                ConversationRecord(
                    owner_type="session",
                    owner_id="session-1",
                    title="invalid",
                )

    async def test_legacy_session_migration_preserves_tool_pairing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_store = SessionStore(root / "sessions")
            session = Session(
                session_id="session-legacy",
                title="Legacy",
                workspace_path=tmp,
            )
            session.conversation.addMessage(UserMessage(content="inspect"))
            session.conversation.addMessage(
                ToolCallMessage(
                    tool_call_id="call-1",
                    tool_name="read_file",
                    arguments={"path": "README.md"},
                )
            )
            session.conversation.addMessage(
                ToolResultMessage(
                    tool_call_id="call-1",
                    tool_name="read_file",
                    result="contents",
                )
            )
            session.conversation.addMessage(AssistantMessage(content="done"))
            legacy_store.save(session)

            repository = ConversationRepository(root / "sjtuclaw.db")
            await repository.initialize()
            migrated = await repository.migrateLegacyFile(
                root / "sessions" / "session-legacy.json",
                "session",
            )
            self.assertIsNotNone(migrated)
            assert migrated is not None
            self.assertEqual(migrated.owner_id, "session-legacy")
            self.assertEqual(len(migrated.history), 4)
            encoded = (
                root / "sessions" / "session-legacy.json"
            ).read_text(encoding="utf-8")
            self.assertIn("session-legacy", encoded)

    async def test_different_owners_can_be_stored_independently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repository = ConversationRepository(Path(tmp) / "sjtuclaw.db")
            await repository.initialize()
            await asyncio.gather(
                repository.create(
                    ConversationRecord(
                        owner_type="session",
                        owner_id="session-1",
                        title="one",
                        workspace_path=tmp,
                    )
                ),
                repository.create(
                    ConversationRecord(
                        owner_type="session",
                        owner_id="session-2",
                        title="two",
                        workspace_path=tmp,
                    )
                ),
            )
            records = await repository.list("session")
            self.assertEqual(
                {record.owner_id for record in records},
                {"session-1", "session-2"},
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
