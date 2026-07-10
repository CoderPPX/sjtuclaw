from typing import Any
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent.attachments.Attachment import Attachment, SOURCE_WEB_UPLOAD
from agent.persistence import atomicWriteJson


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

    Metadata is persisted to ``data/sessions/<sid>/attachments/index.json`` so
    attachments survive restarts (the bytes themselves are persisted by
    AttachmentStore). This is the single funnel for all file-input sources:
    web upload / paste / drag-drop / /file all go through ``createAttachment``.
    """

    def __init__(self, attachment_store: AttachmentStore) -> None:
        self._store = attachment_store
        self._metadata: dict[str, dict[str, dict[str, Any]]] = {}  # session_id -> attachment_id -> meta
        self._loadAll()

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
        meta = self._addMeta(session_id, attachment_id, filename, mime_type, len(content), source, original_path)
        try:
            self._persist(session_id)
        except OSError:
            # Persist failed: roll back so memory and disk stay consistent
            # (no orphaned bytes, no phantom metadata).
            self._metadata.get(session_id, {}).pop(attachment_id, None)
            self._store.delete(session_id, attachment_id)
            raise AttachmentStoreError(f"Failed to persist attachment metadata for {session_id}")
        return Attachment.fromDict(meta)

    def list(self, session_id: str) -> list[Attachment]:
        return [Attachment.fromDict(m) for m in self._metadata.get(session_id, {}).values()]

    def get(self, session_id: str, attachment_id: str) -> Attachment | None:
        meta = self._metadata.get(session_id, {}).get(attachment_id)
        return Attachment.fromDict(meta) if meta else None

    def loadContent(self, session_id: str, attachment_id: str) -> bytes | None:
        return self._store.load(session_id, attachment_id)

    def delete(self, session_id: str, attachment_id: str) -> None:
        # Remove metadata + persist FIRST, then delete bytes. A persist failure
        # leaves bytes+meta both present (consistent) rather than a phantom
        # attachment whose bytes are gone but metadata survives a restart.
        meta = self._metadata.get(session_id, {}).pop(attachment_id, None)
        if meta is None:
            return
        try:
            self._persist(session_id)
        except OSError:
            # Roll back the in-memory removal so state stays consistent.
            self._metadata.setdefault(session_id, {})[attachment_id] = meta
            raise AttachmentStoreError(f"Failed to persist attachment deletion for {session_id}")
        self._store.delete(session_id, attachment_id)

    def deleteForSession(self, session_id: str) -> None:
        """Remove ALL of a session's attachments (metadata + bytes)."""
        self._metadata.pop(session_id, None)
        session_dir = self._store._sessionDir(session_id)
        if session_dir.exists():
            shutil.rmtree(session_dir, ignore_errors=True)

    # ── internals ───────────────────────────────────────────────────────
    def _addMeta(
        self,
        session_id: str,
        attachment_id: str,
        filename: str,
        mime_type: str,
        size: int,
        source: str,
        original_path: str | None,
    ) -> dict[str, Any]:
        meta = {
            "attachment_id": attachment_id,
            "filename": filename,
            "mime_type": mime_type,
            "size": size,
            "source": source,
            "original_path": original_path,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._metadata.setdefault(session_id, {})[attachment_id] = meta
        return meta

    def _indexPath(self, session_id: str) -> Path:
        return ATTACHMENTS_ROOT / session_id / "attachments" / INDEX_FILENAME

    def _persist(self, session_id: str) -> None:
        """Atomically write this session's metadata to index.json.

        Raises OSError on failure (callers roll back); never silently drops.
        Atomic via temp file + os.replace (in atomicWriteJson), so a crash
        mid-write cannot leave a truncated/corrupt index.json.
        """
        path = self._indexPath(session_id)
        metas = list(self._metadata.get(session_id, {}).values())
        atomicWriteJson(path, metas, indent=2)

    def _loadAll(self) -> None:
        """Load every session's index.json on startup."""
        if not ATTACHMENTS_ROOT.exists():
            return
        for sess_dir in ATTACHMENTS_ROOT.iterdir():
            if not sess_dir.is_dir():
                continue
            idx = sess_dir / "attachments" / INDEX_FILENAME
            if not idx.exists():
                continue
            try:
                metas = json.loads(idx.read_text(encoding="utf-8"))
                if isinstance(metas, list):
                    self._metadata[sess_dir.name] = {
                        m["attachment_id"]: m for m in metas if isinstance(m, dict) and "attachment_id" in m
                    }
            except (json.JSONDecodeError, KeyError, OSError):
                continue
