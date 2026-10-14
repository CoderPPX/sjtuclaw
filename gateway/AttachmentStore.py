from typing import Any, Callable
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent.attachments.Attachment import Attachment
from agent.persistence import atomicWriteJson, jsonFileLock


ATTACHMENTS_ROOT = Path("data/sessions")
INDEX_FILENAME = "index.json"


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
    """Tracks attachment metadata per session; implements AttachmentService.

    Metadata lives in ``data/sessions/<sid>/attachments/index.json`` and is read
    from disk on every access. The desktop app and a second webserver share this
    directory, and an in-memory copy would either hide the other's uploads or -
    worse - write its own stale snapshot back over them. Reading each time also
    keeps the index off the event loop's hot path entirely.

    All paths are the single funnel for file input: web upload / paste /
    drag-drop / /file all go through ``createAttachment``.
    """

    def __init__(self, attachment_store: AttachmentStore) -> None:
        self._store = attachment_store

    # ── AttachmentService ────────────────────────────────────────────────
    def createAttachment(
        self,
        session_id: str,
        content: bytes,
        filename: str,
        mime_type: str,
        source: str,
        original_path: str | None = None,
    ) -> Attachment:
        """Persist content + metadata and return the new Attachment."""
        attachment_id = self._store.save(session_id, filename, content)
        meta = {
            "attachment_id": attachment_id,
            "filename": filename,
            "mime_type": mime_type,
            "size": len(content),
            "source": source,
            "original_path": original_path,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            self._mutate(session_id, lambda metas: metas.update({attachment_id: meta}))
        except OSError:
            # No index entry means no attachment anyone can find: drop the bytes.
            self._store.delete(session_id, attachment_id)
            raise AttachmentStoreError(
                f"Failed to persist attachment metadata for {session_id}"
            )
        return Attachment.fromDict(meta)

    def list(self, session_id: str) -> list[Attachment]:
        return [
            Attachment.fromDict(meta)
            for meta in self._read(self._indexPath(session_id)).values()
        ]

    def get(self, session_id: str, attachment_id: str) -> Attachment | None:
        meta = self._read(self._indexPath(session_id)).get(attachment_id)
        return Attachment.fromDict(meta) if meta else None

    def loadContent(self, session_id: str, attachment_id: str) -> bytes | None:
        return self._store.load(session_id, attachment_id)

    def delete(self, session_id: str, attachment_id: str) -> None:
        # Metadata first, then bytes: a failure in between leaves an attachment
        # that still resolves rather than one whose bytes are gone but whose
        # index entry survived a restart.
        if attachment_id not in self._read(self._indexPath(session_id)):
            return
        try:
            self._mutate(
                session_id, lambda metas: metas.pop(attachment_id, None)
            )
        except OSError as error:
            raise AttachmentStoreError(
                f"Failed to persist attachment deletion for {session_id}: {error}"
            )
        self._store.delete(session_id, attachment_id)

    def deleteForSession(self, session_id: str) -> None:
        """Remove ALL of a session's attachments (metadata + bytes)."""
        session_dir = self._store._sessionDir(session_id)
        if session_dir.exists():
            shutil.rmtree(session_dir, ignore_errors=True)

    # ── internals ───────────────────────────────────────────────────────
    def _indexPath(self, session_id: str) -> Path:
        return ATTACHMENTS_ROOT / session_id / "attachments" / INDEX_FILENAME

    def _mutate(
        self,
        session_id: str,
        change: Callable[[dict[str, dict[str, Any]]], None],
    ) -> None:
        """Read-modify-write one session's index under its cross-process lock.

        The lock is what makes a peer's concurrent upload survive: without it
        both sides read the old index and the last writer silently deletes the
        other's entry.
        """
        path = self._indexPath(session_id)
        with jsonFileLock(path):
            metas = self._read(path)
            change(metas)
            atomicWriteJson(path, list(metas.values()), indent=2)

    @staticmethod
    def _read(path: Path) -> dict[str, dict[str, Any]]:
        """One session's metadata by attachment id; a missing index is empty."""
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, list):
            return {}
        return {
            str(meta["attachment_id"]): meta
            for meta in raw
            if isinstance(meta, dict) and "attachment_id" in meta
        }
