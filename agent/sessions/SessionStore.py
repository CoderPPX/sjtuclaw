import json
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.sessions.Session import Session
from agent.context.Summary import Summary
from agent.runtime.Messages import BaseMessage


SESSION_DIR = Path("data/sessions")


class SessionStoreError(Exception):
    """Raised when session persistence operations fail."""
    pass


class SessionStore:
    """Handles JSON persistence of Session objects.

    Each session is stored as a single JSON file in data/sessions/.
    """

    def __init__(self) -> None:
        SESSION_DIR.mkdir(parents=True, exist_ok=True)

    def _sessionPath(self, session_id: str) -> Path:
        return SESSION_DIR / f"{session_id}.json"

    def save(self, session: Session) -> None:
        """Save a session to disk."""
        data: dict[str, Any] = {
            "session_id": session.session_id,
            "title": session.title,
            "workspace_path": session.workspace_path,
            "messages": [m.toDict() for m in session.conversation.getMessages()],
            "created_at": session.created_at.isoformat(),
            "updated_at": session.updated_at.isoformat(),
            "compacted_up_to": session.compacted_up_to,
        }

        if session.summary is not None and not session.summary.is_empty:
            data["summary"] = {
                "content": session.summary.content,
                "updated_at": session.summary.updated_at.isoformat(),
            }

        path = self._sessionPath(session.session_id)
        try:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        except OSError as e:
            raise SessionStoreError(f"Failed to save session: {e}")

    def load(self, session_id: str) -> Session:
        """Load a session from disk.

        Raises:
            SessionStoreError: If the file is missing or invalid JSON.
        """
        path = self._sessionPath(session_id)
        if not path.exists():
            raise SessionStoreError(f"Session file not found: {path}")

        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise SessionStoreError(f"Invalid session file: {e}")

        compacted_up_to = data.get("compacted_up_to", 0)
        session = Session(
            session_id=data["session_id"],
            title=data.get("title", "Default"),
            workspace_path=data.get("workspace_path", ""),
            compacted_up_to=compacted_up_to,
        )

        # Load messages as Protocol Messages
        for msg_data in data.get("messages", []):
            msg = BaseMessage.fromDict(msg_data)
            session.conversation.addMessage(msg)

        # Restore summary if present (safe key access)
        summary_data = data.get("summary")
        if summary_data and isinstance(summary_data, dict):
            summary_content = summary_data.get("content", "")
            summary_updated_at = None
            if summary_data.get("updated_at"):
                try:
                    summary_updated_at = datetime.fromisoformat(summary_data["updated_at"])
                except (ValueError, TypeError):
                    summary_updated_at = None
            session._summary = Summary(
                content=summary_content,
                updated_at=summary_updated_at,
            )

        # Restore original updated_at after creating the session
        if data.get("updated_at"):
            try:
                session._updated_at = datetime.fromisoformat(data["updated_at"])
            except (ValueError, TypeError):
                pass

        return session

    def delete(self, session_id: str) -> None:
        """Delete a session file from disk."""
        path = self._sessionPath(session_id)
        if path.exists():
            try:
                path.unlink()
            except OSError as e:
                raise SessionStoreError(f"Failed to delete session: {e}")

    def list(self) -> list[str]:
        """List all session IDs available on disk."""
        if not SESSION_DIR.exists():
            return []
        return sorted(
            p.stem for p in SESSION_DIR.iterdir() if p.suffix == ".json"
        )
