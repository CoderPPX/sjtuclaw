"""The desktop shell's translated strings.

Same JSON catalogs the WebGUI bundles, so a label cannot read one language in
the window and another in the tray. The locale is read per call rather than
cached: the shell rebuilds its native menus when the preference changes, and a
file read is cheaper than an invalidation protocol.
"""

from __future__ import annotations

from typing import Any

from app.i18n.Catalog import translate
from app.i18n.Locale import normalizeLocale


def desktopLocale() -> str:
    from app.webgui.UiConfig import loadUiConfig
    return normalizeLocale(loadUiConfig("webgui").default_locale)


def t(key: str, **params: Any) -> str:
    return translate(key, desktopLocale(), **params)
