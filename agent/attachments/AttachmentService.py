"""AttachmentService - the Agent core's uniform file-input interface.

The core depends on this Protocol, never on any Gateway/storage concrete class
or any web/CLI platform logic. The Gateway provides the concrete impl (backed
by AttachmentStore + AttachmentIndex); the bridge injects it.

All file-input sources funnel through ``createAttachment``:
  web upload / paste / drag-drop  -> Gateway router -> createAttachment(source=...)
  /file <path>                    -> FileReader.read -> createAttachment(source=file_command, original_path=path)
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from agent.attachments.Attachment import Attachment


class AttachmentService(Protocol):
    """Uniform registration + access for session-bound Attachments."""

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
        ...

    def list(self, session_id: str) -> list[Attachment]:
        """List attachments bound to a session."""
        ...

    def get(self, session_id: str, attachment_id: str) -> Attachment | None:
        ...

    def loadContent(self, session_id: str, attachment_id: str) -> bytes | None:
        """Read an attachment's bytes (for text inline / copy)."""
        ...

    def delete(self, session_id: str, attachment_id: str) -> None:
        ...
