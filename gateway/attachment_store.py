from typing import Any, Dict
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path


ATTACHMENTS_ROOT = Path("data/sessions")


class AttachmentStoreError(Exception):
    """Raised when attachment operations fail."""
    pass


class AttachmentStore:
    """File-based attachment storage. Attachments are stored per session."""

    def _sessionDir(self, session_id: str) -> Path:
        return ATTACHMENTS_ROOT / session_id / "attachments"

    def save(self, session_id: str, filename: str, content: bytes) -> str:
        """Save an attachment for a session. Returns attachment_id."""
        attachment_id = str(uuid.uuid4())
        session_dir = self._sessionDir(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        dest = session_dir / f"{attachment_id}_{filename}"
        try:
            dest.write_bytes(content)
        except OSError as e:
            raise AttachmentStoreError(f"Failed to save attachment: {e}")
        return attachment_id

    def load(self, session_id: str, attachment_id: str) -> bytes | None:
        """Load attachment content."""
        session_dir = self._sessionDir(session_id)
        if not session_dir.exists():
            return None
        for f in session_dir.iterdir():
            if f.name.startswith(attachment_id):
                return f.read_bytes()
        return None

    def delete(self, session_id: str, attachment_id: str) -> None:
        """Delete an attachment."""
        session_dir = self._sessionDir(session_id)
        if not session_dir.exists():
            return
        for f in session_dir.iterdir():
            if f.name.startswith(attachment_id):
                try:
                    f.unlink()
                except OSError:
                    pass

    def getPath(self, session_id: str, attachment_id: str) -> Path | None:
        """Get the path to an attachment file."""
        session_dir = self._sessionDir(session_id)
        if not session_dir.exists():
            return None
        for f in session_dir.iterdir():
            if f.name.startswith(attachment_id):
                return f
        return None


class AttachmentIndex:
    """Tracks attachment metadata per session."""

    def __init__(self, attachment_store: AttachmentStore) -> None:
        self._store = attachment_store
        self._metadata: dict[str, dict[str, dict[str, Any]]] = {}  # session_id -> attachment_id -> meta

    def add(
        self,
        session_id: str,
        attachment_id: str,
        filename: str,
        mime_type: str,
        size: int,
    ) -> dict:
        """Register attachment metadata."""
        meta = {
            "attachment_id": attachment_id,
            "filename": filename,
            "mime_type": mime_type,
            "size": size,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if session_id not in self._metadata:
            self._metadata[session_id] = {}
        self._metadata[session_id][attachment_id] = meta
        return meta

    def list(self, session_id: str) -> list[dict[str, Any]]:
        """List attachments for a session."""
        return list(self._metadata.get(session_id, {}).values())

    def get(self, session_id: str, attachment_id: str) -> dict[str, Any] | None:
        """Get a single attachment's metadata."""
        return self._metadata.get(session_id, {}).get(attachment_id)

    def delete(self, session_id: str, attachment_id: str) -> None:
        """Remove metadata entry."""
        if session_id in self._metadata:
            self._metadata[session_id].pop(attachment_id, None)
