"""Translate a key against the shared locale catalogs.

The JSON files under ``locales/`` are the single source of truth: the WebGUI
bundles them at build time (``app/webgui/lib/i18n.js``) and Python reads them at
runtime, so the two surfaces cannot drift apart.

Interpolation uses ``{name}`` placeholders. Unknown placeholders and stray
braces are left alone rather than raising, because a missing translation must
never take down a screen.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.i18n.Locale import BASE_LOCALE, DEFAULT_LOCALE, normalizeLocale

LOCALE_DIR: Path = Path(__file__).resolve().parent / "locales"
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


@lru_cache(maxsize=None)
def _catalog(locale: str) -> dict[str, str]:
    path = LOCALE_DIR / f"{locale}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(raw, dict) else {}


def _interpolate(text: str, params: dict[str, Any]) -> str:
    if not params:
        return text
    return _PLACEHOLDER.sub(
        lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0),
        text,
    )


def translate(key: str, locale: str | None = None, **params: Any) -> str:
    """Look ``key`` up in ``locale``, falling back to the base catalog.

    An unknown key returns the key itself: visible and greppable, which beats a
    crash or a silent empty string.
    """
    active = normalizeLocale(locale or DEFAULT_LOCALE)
    for candidate in (active, BASE_LOCALE):
        text = _catalog(candidate).get(key)
        if text is not None:
            return _interpolate(text, params)
    return key


def renderMessage(message: Any, locale: str | None = None, fallback: str = "") -> str:
    """Render only an explicit descriptor; strings are never guessed/translated."""
    if not isinstance(message, dict):
        return fallback
    reason = next((message[key] for key in ("message", "detail")
                   if isinstance(message.get(key), str) and message[key].strip()), fallback)
    if not isinstance(message.get("code"), str) or message["code"] in {"errors.agentFailed", "errors.requestFailed", "run.unknownError"}:
        return reason
    values = message.get("params") or {}
    params = {key: renderMessage(value, locale) if isinstance(value, dict) and "code" in value else value
              for key, value in values.items()}
    text = translate(message["code"], locale, **params)
    return reason if text == message["code"] else text
