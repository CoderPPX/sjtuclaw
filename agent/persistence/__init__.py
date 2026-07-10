"""Shared JSON persistence helpers.

The per-object stores (SessionStore, SchedulerStore, ApprovalStore, MemoryStore,
AttachmentIndex) all serialize objects to JSON files. These helpers give them
one atomic write + read path so a crash mid-write cannot leave a truncated or
corrupt file (temp file + os.replace) - the same guarantee AttachmentIndex has.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def atomicWriteJson(path: Path, data: Any, indent: int = 2, ensure_ascii: bool = False) -> None:
    """Atomically write JSON to ``path`` (temp file + os.replace).

    A crash mid-write cannot leave a truncated/corrupt file: the temp file is
    written fully, then atomically renamed onto the target. Raises OSError on
    failure (callners wrap it in their store-specific error).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=ensure_ascii), encoding="utf-8")
    os.replace(tmp, path)


def readJsonFile(path: Path) -> Any:
    """Read and parse JSON from ``path`` (UTF-8). Raises json.JSONDecodeError."""
    return json.loads(path.read_text(encoding="utf-8"))


def atomicWriteText(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Atomically write text to ``path`` (temp file + os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)
