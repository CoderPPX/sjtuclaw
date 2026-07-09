"""Agent-core attachment abstractions (uniform file-input interface)."""

from __future__ import annotations

from agent.attachments.Attachment import (
    SOURCE_DRAG_DROP, SOURCE_FILE_COMMAND, SOURCE_PASTE, SOURCE_WEB_UPLOAD,
    SOURCES, Attachment,
)
from agent.attachments.AttachmentService import AttachmentService
from agent.attachments.FileReader import FileReadError, FileReader

__all__ = [
    "Attachment", "AttachmentService", "FileReader", "FileReadError",
    "SOURCE_WEB_UPLOAD", "SOURCE_FILE_COMMAND", "SOURCE_PASTE", "SOURCE_DRAG_DROP",
    "SOURCES",
]
