"""FileReader - the Agent core's interface for reading a local file (for /file).

The ``/file <path>`` command reads a server-local file. Per the project's
hard constraint, all local filesystem access goes through the Gateway; the
core depends only on this Protocol. The Gateway provides ``LocalFileReader``.

``/file`` and web uploads are user-initiated attachments: they bypass approval
and do not touch the workspace, so FileReader reads any path the user names
(no sandbox) - it is the user reading their own file, like a browser upload.
"""

from __future__ import annotations

from typing import Protocol


class FileReadError(Exception):
    """Raised when a local file cannot be read."""


class FileReader(Protocol):
    def read(self, path: str) -> bytes:
        """Read a local file's bytes. Raise FileReadError if missing/unreadable."""
        ...

    def detectMime(self, path: str) -> str:
        """Best-effort MIME detection from the path/filename."""
        ...
