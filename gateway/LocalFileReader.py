"""LocalFileReader - the Gateway's concrete FileReader for /file.

Reads a server-local file's bytes. /file and web uploads are user-initiated
attachments: they bypass approval and do not touch the workspace, so this reads
any path the user names (no sandbox) - it is the user reading their own file.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

import mimetypes
from pathlib import Path

from agent.attachments.FileReader import FileReadError


class LocalFileReader:
    """Reads local files + best-effort MIME detection (FileReader impl)."""

    def read(self, path: str) -> bytes:
        p = Path(path).expanduser()
        if not p.is_file():
            raise FileReadError(LocalizedText('errors.fileNotFound', f"Not a readable file: {path}"))
        try:
            return p.read_bytes()
        except OSError as e:
            raise FileReadError(LocalizedText('errors.fileNotFound', f"Failed to read {path}: {e}"))

    def detectMime(self, path: str) -> str:
        mime, _ = mimetypes.guess_type(path)
        return mime or "application/octet-stream"
