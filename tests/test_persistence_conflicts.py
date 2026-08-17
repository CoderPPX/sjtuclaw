"""Phase 0 characterization tests for persistence consistency."""

from __future__ import annotations

from contextlib import contextmanager
import importlib
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.chats.Chat import Chat  # noqa: E402
from agent.chats.ChatStore import ChatStore, ChatStoreError  # noqa: E402
from agent.runtime.Messages import AssistantMessage, UserMessage  # noqa: E402


class PersistenceConflictCharacterizationTest(unittest.TestCase):
    def test_roundtrip_preserves_chat_metadata_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp))
            chat = Chat(chat_id="chat-1", title="baseline")
            chat.conversation.addMessage(UserMessage(content="hello"))
            store.save(chat)

            loaded = store.load("chat-1")
            self.assertEqual(loaded.title, "baseline")
            self.assertEqual(
                [message.content for message in loaded.conversation.getMessages()],
                ["hello"],
            )

    def test_stale_snapshot_cannot_silently_overwrite_newer_history(self) -> None:
        """Stale JSON writers must fail with an explicit revision conflict."""
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp))
            initial = Chat(chat_id="chat-1", title="baseline")
            initial.conversation.addMessage(UserMessage(content="hello"))
            store.save(initial)

            stale = store.load("chat-1")
            latest = store.load("chat-1")
            stale.title = "renamed from stale object"
            latest.conversation.addMessage(AssistantMessage(content="new reply"))

            store_module = importlib.import_module("agent.chats.ChatStore")
            original_lock = store_module.jsonFileLock
            stale_ready = threading.Event()
            allow_stale = threading.Event()
            stale_thread_id: dict[str, int] = {}
            writer_error: list[BaseException] = []

            @contextmanager
            def interleaving_lock(path, *, exclusive=True):
                if (
                    exclusive
                    and threading.get_ident() == stale_thread_id.get("id")
                ):
                    stale_ready.set()
                    if not allow_stale.wait(2):
                        raise AssertionError("stale writer was not released")
                with original_lock(path, exclusive=exclusive):
                    yield

            def save_stale() -> None:
                stale_thread_id["id"] = threading.get_ident()
                try:
                    store.save(stale)
                except BaseException as error:  # noqa: BLE001
                    writer_error.append(error)

            with mock.patch.object(
                store_module,
                "jsonFileLock",
                interleaving_lock,
            ):
                writer = threading.Thread(target=save_stale)
                writer.start()
                self.assertTrue(stale_ready.wait(2))

                # The newer object reaches disk before the stale writer.
                store.save(latest)
                allow_stale.set()
                writer.join(2)
                self.assertFalse(writer.is_alive())

            loaded = store.load("chat-1")
            contents = [
                message.content
                for message in loaded.conversation.getMessages()
            ]
            self.assertIn(
                "new reply",
                contents,
                "stale JSON snapshot silently erased newer history",
            )
            self.assertEqual(len(writer_error), 1)
            self.assertIsInstance(writer_error[0], ChatStoreError)


if __name__ == "__main__":
    unittest.main(verbosity=2)
