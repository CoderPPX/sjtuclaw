import json
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.sessions.Session import Session
from agent.context.Summary import Summary
from agent.runtime.Messages import BaseMessage
from agent.persistence import atomicWriteJson, jsonFileLock, readJsonFile


SESSION_DIR = Path("data/sessions")


class SessionStoreError(Exception):
    """Raised when session persistence operations fail."""
    pass


class SessionStore:
    """Handles JSON persistence of Session objects.

    Each session is stored as a single JSON file in data/sessions/ (or
    ``root`` if provided - allows tests to use a tmp_path without chdir).
    """

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or SESSION_DIR).mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or SESSION_DIR

    def _sessionPath(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def save(self, session: Session) -> None:
        """Save a session to disk."""
        data: dict[str, Any] = {
            "session_id": session.sessionId,
            "title": session.title,
            "workspace_path": session.workspacePath,
            "messages": [m.toDict() for m in session.conversation.getMessages()],
            "created_at": session.createdAt.isoformat(),
            "updated_at": session.updatedAt.isoformat(),
            "compacted_up_to": session.compactedUpTo,
            "approval_mode": session.approvalMode,
            "model_selection": (
                session.modelSelection.model_dump(mode="json")
                if session.modelSelection is not None else None
            ),
            "presented_attachment_ids": sorted(session.presentedAttachmentIds),
            "skill_usage": list(session.skillUsageRecords),
        }

        if session.summary is not None and not session.summary.isEmpty:
            data["summary"] = {
                "content": session.summary.content,
                "updated_at": session.summary.updatedAt.isoformat(),
            }

        path = self._sessionPath(session.sessionId)
        try:
            with jsonFileLock(path):
                current_revision = 0
                if path.exists():
                    current_revision = int(readJsonFile(path).get("revision", 0))
                if current_revision != session.persistedRevision:
                    raise SessionStoreError(
                        f"Stale session revision for {session.sessionId}: "
                        f"expected {session.persistedRevision}, current {current_revision}"
                    )
                data["revision"] = current_revision + 1
                atomicWriteJson(path, data)
                session.markPersistedRevision(current_revision + 1)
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
            with jsonFileLock(path, exclusive=False):
                data = readJsonFile(path)
        except (OSError, json.JSONDecodeError) as e:
            raise SessionStoreError(f"Invalid session file: {e}")

        compacted_up_to = data.get("compacted_up_to", 0)
        session = Session(
            session_id=data["session_id"],
            title=data.get("title", "Default"),
            workspace_path=data.get("workspace_path", ""),
            compacted_up_to=compacted_up_to,
            approval_mode=data.get("approval_mode", "ask"),
            model_selection=data.get("model_selection"),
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
        session.markPersistedRevision(int(data.get("revision", 0)))

        # Restore presented attachment ids (once-presented attachments)
        for aid in data.get("presented_attachment_ids", []):
            session.markAttachmentPresented(str(aid))

        for record in data.get("skill_usage", []):
            if isinstance(record, dict):
                session.addSkillUsageRecord(record)

        return session

    def delete(self, session_id: str) -> None:
        """Delete a session file from disk."""
        path = self._sessionPath(session_id)
        try:
            with jsonFileLock(path):
                if not path.exists():
                    return
                path.unlink()
        except OSError as e:
            raise SessionStoreError(f"Failed to delete session: {e}")

    def list(self) -> list[str]:
        """List all session IDs available on disk."""
        d = self._dir
        if not d.exists():
            return []
        return sorted(p.stem for p in d.iterdir() if p.suffix == ".json")
