"""UI theme config for the WebGUI, loaded per entry point.

Two independent config files under ``config/`` let the desktop (webgui) and the
browser (webserver) default to different themes:

  - ``config/webgui.json``    desktop entry (loaded via ``?entry=webgui``)
  - ``config/webserver.json`` browser entry (default)

Each file::

    {"default_theme": "<id>", "themes": [{id,name,tone,desc,swatches}, ...],
     "default_accent": "green", "accents": [{id,name,color,desc}, ...],
     "default_locale": "en", "revision": 0}

Actual theme colors stay in ``app/webgui/app.css`` (``[data-theme="light"]``
and ``[data-theme="dark"]`` blocks); accent tokens are selected independently
with ``[data-accent="<id>"]``. This config drives the settings picker and
defaults applied at startup. Missing or malformed files and invalid persisted
 preference values fall back to safe defaults; the fallback is also what the
 settings endpoint uses as its base before writing a corrected config.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agent.persistence import atomicWriteJson, jsonFileLock
from app.i18n.Locale import DEFAULT_LOCALE, LOCALES, normalizeLocale

CONFIG_DIR: Path = Path("config")
VALID_ENTRIES: tuple[str, ...] = ("webgui", "webserver")


class UiConfigError(Exception):
    """Raised when a UI config file is malformed or the entry is unknown."""


class UiConfigConflict(UiConfigError):
    """Raised when a stale browser tab tries to overwrite newer preferences."""


@dataclass(frozen=True)
class UiTheme:
    id: str
    name: str
    tone: str
    desc: str
    swatches: list[str]


@dataclass(frozen=True)
class UiAccent:
    id: str
    name: str
    color: str
    desc: str


@dataclass(frozen=True)
class UiConfig:
    default_theme: str
    themes: list[UiTheme]
    default_accent: str
    accents: list[UiAccent]
    default_locale: str = DEFAULT_LOCALE
    revision: int = 0


def _defaultThemes() -> list[UiTheme]:
    # Kept in sync with FALLBACK_THEMES in app/webgui/app.jsx so the app works
    # with no config files present. The product intentionally exposes only two
    # stable modes; the palette is defined in the final token layer of app.css.
    return [
        UiTheme(
            "light", "Light", "light",
            "Quiet white canvas with neutral conversation surfaces.",
            ["#ffffff", "#f9f9f9", "#10a37f", "#0d0d0d"],
        ),
        UiTheme(
            "dark", "Dark", "dark",
            "ChatGPT-inspired charcoal canvas with restrained contrast.",
            ["#212121", "#171717", "#10a37f", "#ececec"],
        ),
    ]


def _defaultAccents() -> list[UiAccent]:
    """Accent choices shared by the settings picker and fallback config."""
    return [
        UiAccent("green", "Green", "#10a37f", "ChatGPT-inspired calm green."),
        UiAccent("blue", "Blue", "#60a5fa", "A clear, readable blue."),
        UiAccent("purple", "Purple", "#a78bfa", "A focused, cool purple."),
        UiAccent("orange", "Orange", "#f2994a", "A warm, energetic orange."),
        UiAccent("yellow", "Yellow", "#e2b857", "A soft, readable yellow."),
        UiAccent("rose", "Rose", "#ef8eb1", "A soft rose highlight."),
    ]


def defaultUiConfig() -> UiConfig:
    """The fallback config used when a config file is absent."""
    return UiConfig(
        default_theme="dark",
        themes=_defaultThemes(),
        default_accent="green",
        accents=_defaultAccents(),
        default_locale=DEFAULT_LOCALE,
        revision=0,
    )


def _configPath(entry: str) -> Path:
    if entry not in VALID_ENTRIES:
        raise UiConfigError(
            LocalizedText('errors.preferenceInvalid', f"Unknown UI entry: {entry!r} (expected one of {VALID_ENTRIES})")
        )
    return CONFIG_DIR / f"{entry}.json"


def _sourcePath(entry: str) -> Path | None:
    path = _configPath(entry)
    if path.is_file():
        return path
    example = CONFIG_DIR / f"{entry}.example.json"
    return example if example.is_file() else None


def _readRawConfig(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def saveUiPreferences(
    entry: str,
    *,
    default_theme: str | None = None,
    default_accent: str | None = None,
    default_locale: str | None = None,
    expected_revision: int | None = None,
) -> UiConfig:
    """Persist one or both UI preferences into the entry's config file.

    The complete validated config is written to ``config/<entry>.json``. If
    that file does not exist, the example config is used as the starting point;
    malformed or stale defaults are normalized before the write. An optional
    revision makes concurrent browser-tab writes compare-and-swap operations.
    """
    path = _configPath(entry)
    # Use the same sidecar lock convention as sessions/chats so two browser
    # tabs cannot interleave a preference update with an atomic replacement.
    with jsonFileLock(path):
        current = loadUiConfig(entry)
        if expected_revision is not None and expected_revision != current.revision:
            raise UiConfigConflict(
                LocalizedText('errors.preferenceChanged', f"UI preferences changed in another tab (expected revision {expected_revision}, "
                f"current revision {current.revision})")
            )
        if default_theme is not None and default_theme not in {t.id for t in current.themes}:
            raise UiConfigError(LocalizedText('errors.preferenceInvalid', f"Invalid theme for {entry}: {default_theme!r}"))
        if default_accent is not None and default_accent not in {a.id for a in current.accents}:
            raise UiConfigError(LocalizedText('errors.preferenceInvalid', f"Invalid accent for {entry}: {default_accent!r}"))
        if default_locale is not None and default_locale not in LOCALES:
            raise UiConfigError(LocalizedText('errors.preferenceInvalid', f"Invalid locale for {entry}: {default_locale!r}"))

        data = asdict(current)
        if default_theme is not None:
            data["default_theme"] = default_theme
        if default_accent is not None:
            data["default_accent"] = default_accent
        if default_locale is not None:
            data["default_locale"] = default_locale
        data["revision"] = current.revision + 1
        atomicWriteJson(path, data)
    return loadUiConfig(entry)


def loadUiConfig(entry: str) -> UiConfig:
    """Load the UI config for ``entry`` ('webgui' or 'webserver').

    Missing, malformed, or stale preference values fall back to safe defaults.
    The entry name itself is still validated and raises ``UiConfigError`` when
    it is unknown.
    """
    path = _sourcePath(entry)
    if path is None:
        return defaultUiConfig()
    raw = _readRawConfig(path)
    if not isinstance(raw, dict) or "themes" not in raw or "default_theme" not in raw:
        return defaultUiConfig()

    default_theme = raw["default_theme"]

    themes_raw = raw["themes"]
    if not isinstance(themes_raw, list) or not themes_raw:
        return defaultUiConfig()

    themes: list[UiTheme] = []
    for t in themes_raw:
        if not isinstance(t, dict):
            return defaultUiConfig()
        try:
            themes.append(UiTheme(
                id=str(t["id"]),
                name=str(t["name"]),
                tone=str(t["tone"]),
                desc=str(t.get("desc", "")),
                swatches=[str(c) for c in t.get("swatches", [])],
            ))
        except (KeyError, TypeError):
            return defaultUiConfig()
    if not themes or any(not theme.id for theme in themes):
        return defaultUiConfig()

    if not isinstance(default_theme, str) or default_theme not in {t.id for t in themes}:
        return defaultUiConfig()

    accents_raw = raw.get("accents")
    if accents_raw is None:
        accents = _defaultAccents()
    elif not isinstance(accents_raw, list) or not accents_raw:
        accents = _defaultAccents()
    else:
        accents: list[UiAccent] = []
        for accent in accents_raw:
            if not isinstance(accent, dict):
                accents = _defaultAccents()
                break
            try:
                accents.append(UiAccent(
                    id=str(accent["id"]),
                    name=str(accent["name"]),
                    color=str(accent["color"]),
                    desc=str(accent.get("desc", "")),
                ))
            except (KeyError, TypeError):
                accents = _defaultAccents()
                break
        if not accents or any(not accent.id for accent in accents):
            accents = _defaultAccents()

    default_accent = raw.get("default_accent", accents[0].id)
    if not isinstance(default_accent, str) or default_accent not in {a.id for a in accents}:
        return defaultUiConfig()
    default_locale = normalizeLocale(raw.get("default_locale", DEFAULT_LOCALE))
    raw_revision = raw.get("revision", 0)
    revision = raw_revision if isinstance(raw_revision, int) and raw_revision >= 0 else 0
    return UiConfig(
        default_theme=default_theme,
        themes=themes,
        default_accent=default_accent,
        accents=accents,
        default_locale=default_locale,
        revision=revision,
    )
