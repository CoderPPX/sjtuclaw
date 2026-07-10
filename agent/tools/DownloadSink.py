"""DownloadSink - the Agent core's interface for registering a file for download.

The DownloadTool (agent core) depends on this Protocol, never on the Gateway's
concrete DownloadRegistry. The Gateway provides the impl; the bridge injects it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class DownloadSink(Protocol):
    def register(self, path: Path) -> str:
        """Register a file for download; returns the download_id."""
        ...
