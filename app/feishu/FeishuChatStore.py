"""Maps Feishu conversation IDs to workspace-free SJTUClaw Chat IDs.

Each Feishu group or direct message gets one persistent Chat.
"""

from __future__ import annotations

from pathlib import Path
import json
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.chats.ChatManager import ChatManager


class FeishuChatStore:
    """Persistent Feishu conversation ID -> SJTUClaw Chat ID mapping."""

    def __init__(self, path: Path = Path("data/feishu_chats.json")) -> None:
        self._path: Path = path
        self._lock = threading.Lock()
        self._map: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._map = data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            self._map = {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(self._map, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def getOrCreate(
        self,
        chat_manager: "ChatManager",
        feishu_chat_id: str,
        title: str,
    ) -> str:
        """Return the internal Chat ID for a Feishu conversation."""
        with self._lock:
            chat_id = self._map.get(feishu_chat_id)
            chat = chat_manager.loadOrGet(chat_id) if chat_id else None
            if chat is None:
                chat = chat_manager.new(title=title)
                self._map[feishu_chat_id] = chat.chat_id
                self._save()
            # Feishu is an unattended bot (cannot render approval prompts), so
            # its chats always run in 'full' auto-approve mode - persisted with
            # the chat via the same per-context mechanism as any other chat.
            if chat.approval_mode != "full":
                chat.approval_mode = "full"
                chat_manager.save(chat.chat_id)
            return chat.chat_id

    def list(self) -> dict[str, str]:
        with self._lock:
            return dict(self._map)
