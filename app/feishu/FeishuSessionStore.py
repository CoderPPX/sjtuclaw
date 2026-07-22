"""Maps Feishu chat_id -> SJTUClaw session_id, persisted to disk.

Each Feishu chat (group or DM) gets one SJTUClaw session bound to a per-chat
workspace directory, so the agent's file tools are isolated per chat.
"""

from __future__ import annotations

from pathlib import Path
import json
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.sessions.SessionManager import SessionManager


class FeishuSessionStore:
    """Persistent chat_id -> session_id mapping."""

    def __init__(self, path: Path = Path("data/feishu_sessions.json")) -> None:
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
        session_manager: "SessionManager",
        chat_id: str,
        workspace_root: str,
        title: str,
    ) -> str:
        """Return the session_id for *chat_id*, creating one if needed."""
        with self._lock:
            sid = self._map.get(chat_id)
            if sid and session_manager.loadOrGet(sid) is not None:
                return sid
            ws = str(Path(workspace_root) / chat_id)
            Path(ws).mkdir(parents=True, exist_ok=True)
            session = session_manager.new(workspace_path=ws, title=title)
            self._map[chat_id] = session.session_id
            self._save()
            return session.session_id

    def list(self) -> dict[str, str]:
        with self._lock:
            return dict(self._map)
