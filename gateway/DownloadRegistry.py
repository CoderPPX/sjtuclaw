"""Shared registry of files registered for download.

``DownloadTool`` registers workspace files here; the Gateway's download router
reads from the same instance to serve them. Keeping the registry outside the
tool lets the Gateway serve a download without touching tool internals.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any


class DownloadRegistry:
    """Maps download_id -> workspace Path (in-memory)."""

    def __init__(self) -> None:
        self._items: dict[str, Path] = {}

    def register(self, path: Path) -> str:
        """Register a file for download; returns the download_id."""
        download_id = str(uuid.uuid4())
        self._items[download_id] = path
        return download_id

    def get(self, download_id: str) -> Path | None:
        return self._items.get(download_id)

    def list(self) -> list[dict[str, Any]]:
        return [
            {"download_id": did, "filename": p.name, "path": str(p)}
            for did, p in self._items.items()
        ]

    def remove(self, download_id: str) -> None:
        self._items.pop(download_id, None)
