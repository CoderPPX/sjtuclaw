"""Supported UI locales.

Simplified and Traditional Chinese are separate catalogs, not a character-level
conversion: word-level terms (软件/軟體, 服务器/伺服器, 视频/影片) and the
one-to-many simplifications (后→後, 于→於, 里→裡) cannot be derived reliably.
"""

from __future__ import annotations

DEFAULT_LOCALE: str = "en"
LOCALES: tuple[str, ...] = ("en", "zh_CN", "zh_TW")
#: Fallback for a key a catalog does not carry.
BASE_LOCALE: str = "en"

LOCALE_LABELS: dict[str, str] = {
    "en": "English",
    "zh_CN": "简体中文",
    "zh_TW": "繁體中文",
}


def normalizeLocale(value: object) -> str:
    """Map any stored/entered value onto a supported locale id."""
    if isinstance(value, str):
        candidate = value.strip().replace("-", "_")
        if candidate in LOCALES:
            return candidate
        # BCP-47 spellings (zh-CN / zh-Hant-TW) still identify a target.
        lowered = candidate.lower()
        if lowered.startswith("zh"):
            return "zh_TW" if any(t in lowered for t in ("tw", "hk", "hant")) else "zh_CN"
        if lowered.startswith("en"):
            return "en"
    return DEFAULT_LOCALE
