"""Cross-thread/process-safe JSON persistence tests."""

from __future__ import annotations

import json
import multiprocessing
import tempfile
import threading
import time
import unittest
from pathlib import Path

from agent.chats.Chat import Chat
from agent.chats.ChatStore import ChatStore
from agent.persistence import atomicWriteJson, jsonFileLock
from agent.sessions.Session import Session
from agent.sessions.SessionStore import SessionStore


def _processLockWorker(path: str, entered, release) -> None:
    with jsonFileLock(Path(path)):
        entered.set()
        release.wait(2)


class JsonFileLockTest(unittest.TestCase):
    def _assertSaveWaitsForLock(self, path: Path, save) -> None:
        started = threading.Event()
        finished = threading.Event()

        def worker() -> None:
            started.set()
            save()
            finished.set()

        with jsonFileLock(path):
            thread = threading.Thread(target=worker)
            thread.start()
            self.assertTrue(started.wait(1))
            time.sleep(0.05)
            self.assertFalse(finished.is_set())

        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(finished.is_set())
        json.loads(path.read_text(encoding="utf-8"))

    def test_session_store_serializes_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session = Session(session_id="session-lock")
            store = SessionStore(root)
            self._assertSaveWaitsForLock(
                root / "session-lock.json",
                lambda: store.save(session),
            )

    def test_chat_store_serializes_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chat = Chat(chat_id="chat-lock")
            store = ChatStore(root)
            self._assertSaveWaitsForLock(
                root / "chat-lock.json",
                lambda: store.save(chat),
            )

    def test_atomic_write_uses_unique_temp_and_cleans_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "state.json"
            atomicWriteJson(path, {"ok": True})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"ok": True})
            self.assertEqual(list(root.glob("*.tmp")), [])

    def test_lock_is_shared_across_processes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.json"
            ctx = multiprocessing.get_context("spawn")
            entered = ctx.Event()
            release = ctx.Event()
            with jsonFileLock(path):
                process = ctx.Process(
                    target=_processLockWorker,
                    args=(str(path), entered, release),
                )
                process.start()
                self.assertFalse(entered.wait(0.2))
            self.assertTrue(entered.wait(2))
            release.set()
            process.join(2)
            self.assertFalse(process.is_alive())
            self.assertEqual(process.exitcode, 0)


if __name__ == "__main__":
    unittest.main()
