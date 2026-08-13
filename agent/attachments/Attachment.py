"""Attachment - the Agent core's uniform file-resource model.

All file-input sources (web upload, /file command, paste, drag-drop) funnel
into one ``Attachment``. The core never cares where a file came from; the
``source`` and ``original_path`` fields preserve provenance for history/reload.

Attachments are session-bound user uploads: they do NOT go through approval and
do NOT live in the workspace (README §6.5). The agent accesses their content
either via the context injection (ContextBuilder lists + inlines text) or via
the ``copy_attachment_to_workspace`` tool + ``read_file`` for binary/large files.
"""

from __future__ import annotations

from typing import Any

# Provenance labels for how an Attachment entered the session.
SOURCE_WEB_UPLOAD = "web_upload"
SOURCE_FILE_COMMAND = "file_command"
SOURCE_PASTE = "paste"
SOURCE_DRAG_DROP = "drag_drop"
SOURCE_MODEL_GENERATED = "model_generated"
SOURCE_FORUM_IMAGE = "shuiyuan_image"
SOURCES = (
    SOURCE_WEB_UPLOAD, SOURCE_FILE_COMMAND, SOURCE_PASTE, SOURCE_DRAG_DROP,
    SOURCE_MODEL_GENERATED, SOURCE_FORUM_IMAGE,
)


class Attachment:
    """A uniform file resource bound to a session."""

    def __init__(
        self,
        attachment_id: str,
        filename: str,
        mime_type: str,
        size: int,
        source: str,
        original_path: str | None = None,
        created_at: str = "",
    ) -> None:
        self.attachment_id = attachment_id
        self.filename = filename
        self.mime_type = mime_type
        self.size = size
        self.source = source
        # Local filesystem path for /file-sourced attachments; None for web/paste/drag.
        self.original_path = original_path
        self.created_at = created_at

    def toDict(self) -> dict[str, Any]:
        return {
            "attachment_id": self.attachment_id,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "size": self.size,
            "source": self.source,
            "original_path": self.original_path,
            "created_at": self.created_at,
        }

    @staticmethod
    def fromDict(d: dict[str, Any]) -> "Attachment":
        return Attachment(
            attachment_id=str(d.get("attachment_id", "")),
            filename=str(d.get("filename", "")),
            mime_type=str(d.get("mime_type", "application/octet-stream")),
            size=int(d.get("size", 0)),
            source=str(d.get("source", SOURCE_WEB_UPLOAD)),
            original_path=d.get("original_path"),
            created_at=str(d.get("created_at", "")),
        )
