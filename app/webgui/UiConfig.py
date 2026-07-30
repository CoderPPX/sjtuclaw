"""UI theme config for the WebGUI, loaded per entry point.

Two independent config files under ``config/`` let the desktop (webgui) and the
browser (webserver) default to different themes:

  - ``config/webgui.json``    desktop entry (loaded via ``?entry=webgui``)
  - ``config/webserver.json`` browser entry (default)

Each file::

    {"default_theme": "<id>", "themes": [{id,name,tone,desc,swatches}, ...]}

Actual theme colors stay in ``app/webgui/app.css`` (``[data-theme="<id>"]``
blocks); this config only drives the theme picker and the default theme applied
when a browser has no stored preference. Missing file -> fallback defaults;
malformed -> raise ``UiConfigError`` (project convention: clear error, no silent
default).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

CONFIG_DIR: Path = Path("config")
VALID_ENTRIES: tuple[str, ...] = ("webgui", "webserver")


class UiConfigError(Exception):
    """Raised when a UI config file is malformed or the entry is unknown."""


@dataclass(frozen=True)
class UiTheme:
    id: str
    name: str
    tone: str
    desc: str
    swatches: list[str]


@dataclass(frozen=True)
class UiConfig:
    default_theme: str
    themes: list[UiTheme]


def _defaultThemes() -> list[UiTheme]:
    # Kept in sync with FALLBACK_THEMES in app/webgui/app.jsx so the app works
    # with no config files present.
    return [
        UiTheme("linen", "Linen", "light", "Warm editorial paper with oxblood accents.",
                ["#f2ede3", "#fffdf8", "#9c4b35", "#20211e"]),
        UiTheme("gallery", "Gallery", "light", "Museum white, mineral grey, and quiet forest.",
                ["#f3f4ef", "#ffffff", "#3f6558", "#1c2420"]),
        UiTheme("frost", "Frost", "light", "Cool daylight with precise cobalt details.",
                ["#edf2f6", "#fbfdff", "#315f91", "#172431"]),
        UiTheme("nocturne", "Nocturne", "dark", "Deep ink, porcelain type, and mint signal.",
                ["#090c0c", "#121716", "#a4e8cb", "#ecf3ef"]),
        UiTheme("aubergine", "Aubergine", "dark", "Plum-black atmosphere with orchid light.",
                ["#130e16", "#1d1621", "#d7a9ea", "#f4ecf5"]),
        UiTheme("graphite", "Graphite", "dark", "Warm carbon with amber instrument light.",
                ["#11110f", "#1b1a17", "#e8aa69", "#f0ece4"]),
    ]


def defaultUiConfig() -> UiConfig:
    """The fallback config used when a config file is absent."""
    return UiConfig(default_theme="nocturne", themes=_defaultThemes())


def loadUiConfig(entry: str) -> UiConfig:
    """Load the UI config for ``entry`` ('webgui' or 'webserver').

    Returns fallback defaults if the file is missing; raises ``UiConfigError``
    if the entry is unknown or the file is malformed.
    """
    if entry not in VALID_ENTRIES:
        raise UiConfigError(
            f"Unknown UI entry: {entry!r} (expected one of {VALID_ENTRIES})"
        )
    path = CONFIG_DIR / f"{entry}.json"
    if not path.is_file():
        # Fall back to the committed {entry}.example.json so per-entry defaults
        # ship out of the box without a copy step. UI config has no secrets, so
        # the example doubles as the default config.
        path = CONFIG_DIR / f"{entry}.example.json"
    if not path.is_file():
        return defaultUiConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise UiConfigError(f"Failed to read {path}: {e}") from e
    if not isinstance(raw, dict) or "themes" not in raw or "default_theme" not in raw:
        raise UiConfigError(f"{path}: expected 'default_theme' and 'themes' fields")

    default_theme = raw["default_theme"]
    if not isinstance(default_theme, str) or not default_theme:
        raise UiConfigError(f"{path}: 'default_theme' must be a non-empty string")

    themes_raw = raw["themes"]
    if not isinstance(themes_raw, list) or not themes_raw:
        raise UiConfigError(f"{path}: 'themes' must be a non-empty list")

    themes: list[UiTheme] = []
    for i, t in enumerate(themes_raw):
        if not isinstance(t, dict):
            raise UiConfigError(f"{path}: themes[{i}] must be an object")
        try:
            themes.append(UiTheme(
                id=str(t["id"]),
                name=str(t["name"]),
                tone=str(t["tone"]),
                desc=str(t.get("desc", "")),
                swatches=[str(c) for c in t.get("swatches", [])],
            ))
        except KeyError as e:
            raise UiConfigError(f"{path}: themes[{i}] missing field {e}") from e

    if not any(t.id == default_theme for t in themes):
        raise UiConfigError(
            f"{path}: default_theme {default_theme!r} not present in themes"
        )
    return UiConfig(default_theme=default_theme, themes=themes)
