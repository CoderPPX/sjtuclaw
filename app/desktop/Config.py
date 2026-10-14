"""Desktop shell settings, kept apart from the web UI theme config.

``config/desktop.json`` holds how the Qt shell manages its own window. It is
deliberately not folded into ``config/webgui.json``: that file is the theme
catalogue the browser entry reads as well, and "close to tray" means nothing to
a browser tab.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agent.persistence import atomicWriteJson, jsonFileLock

CONFIG_PATH: Path = Path("config/desktop.json")


@dataclass(frozen=True)
class DesktopConfig:
    close_to_tray: bool = True
    start_hidden: bool = False


def _fromRaw(raw: Any) -> DesktopConfig:
    defaults = DesktopConfig()
    if not isinstance(raw, dict):
        return defaults
    return DesktopConfig(
        close_to_tray=bool(raw.get("close_to_tray", defaults.close_to_tray)),
        start_hidden=bool(raw.get("start_hidden", defaults.start_hidden)),
    )


def loadDesktopConfig() -> DesktopConfig:
    """Absent or malformed files fall back to defaults: these are preferences,
    not credentials, and a bad file must not stop the shell from starting."""
    if not CONFIG_PATH.is_file():
        return DesktopConfig()
    try:
        return _fromRaw(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return DesktopConfig()


def saveDesktopConfig(**changes: bool) -> DesktopConfig:
    """Merge ``changes`` into the persisted config and return the new state."""
    with jsonFileLock(CONFIG_PATH):
        current = _fromRaw(_readRaw())
        unknown = set(changes) - set(asdict(current))
        if unknown:
            raise ValueError(f"Unknown desktop setting(s): {sorted(unknown)}")
        updated = DesktopConfig(**{**asdict(current), **changes})
        atomicWriteJson(CONFIG_PATH, asdict(updated))
    return updated


def _readRaw() -> Any:
    if not CONFIG_PATH.is_file():
        return None
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
