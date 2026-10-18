"""The locale catalogs are one contract shared by Python and the browser.

``app/i18n/locales/*.json`` is read at runtime by ``app.i18n.Catalog`` and
bundled into ``app/webgui/lib/i18n.js``, so a key that exists in one language
but not another, or a placeholder renamed in translation, silently degrades a
screen. These tests keep the three catalogs in lockstep and check that every key
the source code asks for actually resolves.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.i18n.Catalog import LOCALE_DIR, translate  # noqa: E402
from app.i18n.Locale import (  # noqa: E402
    BASE_LOCALE,
    DEFAULT_LOCALE,
    LOCALES,
    LOCALE_LABELS,
    normalizeLocale,
)

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
#: ``t("a.b")`` / ``tr("a.b")`` call sites, including keyword-argument form.
_KEY_AT_CALL_SITE = re.compile(r"\b(?:t|tr)\(\s*[\"']([A-Za-z][\w]*\.[\w.]+)[\"']")
_JS_SOURCES = tuple(str(p.relative_to(_PROJECT_ROOT)) for p in sorted((_PROJECT_ROOT/"app/webgui").rglob("*")) if p.suffix in {".js",".jsx"} and p.name not in {"app.js","katex-chunk.js"})
#: Site identifiers that build a translation key at runtime.
_SITE_IDS = re.compile(r"const SJTU_SITES = \[(.*?)\];", re.S)
_SITE_ID = re.compile(r'\{key:\s*"(\w+)"')


def _catalog(locale: str) -> dict[str, str]:
    raw: Any = json.loads((LOCALE_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _callSiteKeys() -> dict[str, set[str]]:
    """Keys referenced from source, mapped to the files that reference them."""
    found: dict[str, set[str]] = {}
    for path in sorted((_PROJECT_ROOT / "app").rglob("*.py")):
        for key in _KEY_AT_CALL_SITE.findall(path.read_text(encoding="utf-8")):
            found.setdefault(key, set()).add(str(path.relative_to(_PROJECT_ROOT)))
    for relative in _JS_SOURCES:
        path = _PROJECT_ROOT / relative
        for key in _KEY_AT_CALL_SITE.findall(path.read_text(encoding="utf-8")):
            found.setdefault(key, set()).add(relative)
    return found


class CatalogParityTest(unittest.TestCase):
    def test_every_locale_has_a_file(self) -> None:
        for locale in LOCALES:
            self.assertTrue((LOCALE_DIR / f"{locale}.json").is_file(), locale)

    def test_catalogs_share_the_same_keys(self) -> None:
        base = set(_catalog(BASE_LOCALE))
        self.assertTrue(base)
        for locale in LOCALES:
            if locale == BASE_LOCALE:
                continue
            other = set(_catalog(locale))
            self.assertEqual(
                base - other, set(), f"{locale} is missing keys")
            self.assertEqual(
                other - base, set(), f"{locale} has keys absent from {BASE_LOCALE}")

    def test_traditional_chinese_is_translated_not_copied(self) -> None:
        # zh_TW is its own catalog by decision, not a rewrite of zh_CN. A copy
        # would score 100% identical; a few strings genuinely are the same in
        # both ("取消"), so the bar is a clear minority.
        simplified = _catalog("zh_CN")
        traditional = _catalog("zh_TW")
        identical = {k for k, v in traditional.items() if v == simplified[k]}
        self.assertLess(len(identical), len(simplified) // 4,
                        "zh_TW looks copied from zh_CN")

    def test_placeholders_match_the_base_catalog(self) -> None:
        base = _catalog(BASE_LOCALE)
        for locale in LOCALES:
            if locale == BASE_LOCALE:
                continue
            for key, text in _catalog(locale).items():
                self.assertEqual(
                    sorted(_PLACEHOLDER.findall(base[key])),
                    sorted(_PLACEHOLDER.findall(text)),
                    f"{locale}:{key} placeholders")

    def test_no_value_is_blank(self) -> None:
        for locale in LOCALES:
            for key, text in _catalog(locale).items():
                self.assertTrue(text.strip(), f"{locale}:{key} is empty")

    def test_every_call_site_resolves(self) -> None:
        # The other direction -- every key having a call site -- is deliberately
        # not asserted: keys are sometimes declared ahead of the extraction slice
        # that uses them, and ``t("a" if visible else "b")`` plus data-supplied
        # keys like ``tray.gnomeHint`` are invisible to a static scan.
        declared = set(_catalog(BASE_LOCALE))
        self.assertEqual(
            set(_callSiteKeys()) - declared, set(),
            "call sites asking for an unknown key")

    def test_site_names_cover_the_site_list(self) -> None:
        # ``tr(`settings.site.${site.key}`)`` is invisible to the call-site scan,
        # so the identifiers feeding it are matched against the catalogs here:
        # a missing one prints "settings.site.jwxt" on the card, a stale one is
        # a translation nobody can reach.
        source = (_PROJECT_ROOT / "app/webgui/app.jsx").read_text(encoding="utf-8")
        listed = _SITE_IDS.search(source)
        self.assertIsNotNone(listed, "SJTU_SITES no longer matches this scan")
        keys = set(_SITE_ID.findall(listed.group(1)))
        self.assertTrue(keys)
        for locale in LOCALES:
            names = {
                key[len("settings.site."):]
                for key in _catalog(locale) if key.startswith("settings.site.")
            }
            self.assertEqual(names, keys, f"{locale} site names")


class TranslationTest(unittest.TestCase):
    def test_unknown_key_returns_the_key_itself(self) -> None:
        self.assertEqual(translate("no.such.key", "en"), "no.such.key")

    def test_missing_translation_falls_back_to_base(self) -> None:
        # Parity means this cannot happen from the shipped files, so synthesize
        # it: a key the active locale has not caught up with must still render.
        catalogs = {"en": {"only.english": "Hello"}, "zh_CN": {}}
        with mock.patch(
            "app.i18n.Catalog._catalog", side_effect=lambda loc: catalogs[loc]
        ):
            self.assertEqual(translate("only.english", "zh_CN"), "Hello")

    def test_interpolation_leaves_unknown_placeholders(self) -> None:
        text = translate("tray.unavailable", "en")
        self.assertIn("{backend}", text)
        filled = translate("tray.unavailable", "en", backend="Fake", hint="")
        self.assertIn("Fake", filled)
        self.assertNotIn("{backend}", filled)

    def test_omitted_locale_uses_the_default(self) -> None:
        self.assertEqual(
            translate("nav.newChat"), translate("nav.newChat", DEFAULT_LOCALE))

    def test_bcp47_tags_normalize_onto_catalog_names(self) -> None:
        for tag, expected in (
            ("zh-TW", "zh_TW"),
            ("zh-HK", "zh_TW"),
            ("zh-Hant", "zh_TW"),
            ("zh", "zh_CN"),
            ("zh-CN", "zh_CN"),
            ("zh_Simplified", "zh_CN"),
            ("en-GB", "en"),
            ("fr", DEFAULT_LOCALE),
            ("", DEFAULT_LOCALE),
            (None, DEFAULT_LOCALE),
        ):
            self.assertEqual(normalizeLocale(tag), expected, tag)

    def test_locale_metadata_covers_every_locale(self) -> None:
        self.assertEqual(set(LOCALE_LABELS), set(LOCALES))
        self.assertEqual(BASE_LOCALE, DEFAULT_LOCALE)
        self.assertIn(DEFAULT_LOCALE, LOCALES)

    def test_placeholders_are_not_translated_into_literal_text(self) -> None:
        for locale in LOCALES:
            for key, text in _catalog(locale).items():
                self.assertNotIn(
                    "${", text, f"{locale}:{key} looks like a foreign template")


if __name__ == "__main__":
    unittest.main()


class DisplayBoundaryCoverageTest(unittest.TestCase):
    def test_visible_jsx_literals_have_an_explicit_translation_or_protocol_exemption(self) -> None:
        source = (_PROJECT_ROOT / "app/webgui/app.jsx").read_text()
        # Values are deliberately narrow: identities, wire formats and example
        # syntax stay unchanged. Buttons, accessible names and prose do not.
        protocol = {"OpenAI Chat", "Anthropic Messages", "reasoning_effort", "enable_thinking",
                    "OpenClaw", "SJTUClaw", "edit_file →", "Cron"}
        text_nodes = re.findall(r">([^<>{}\n]+)</[A-Za-z][\w.-]*\s*>", source)
        untranslated = {text.strip() for text in text_nodes
                        if re.search(r"[A-Za-z\u4e00-\u9fff]", text)
                        and not re.search(r"[=;`\"']", text)
                        and text.strip() not in protocol}
        self.assertEqual(untranslated, set())
        attributes = re.findall(r'\b(?:title|placeholder|aria-label|alt)="([^"\n]+)"', source)
        self.assertEqual(set(attributes) - protocol - {"/home/you/project/backend", "*/15 * * * *"}, set())

    def test_css_does_not_reintroduce_generated_english_labels(self) -> None:
        root = _PROJECT_ROOT / "app/webgui"
        for name in ("app.css", "chatgpt.css", "index.html"):
            source = (root / name).read_text()
            words = re.findall(r"content:\s*[\"']([^\"']+)[\"']", source)
            self.assertEqual({word for word in words if re.search(r"[A-Za-z]", word)} - {"you"}, set())
        self.assertRegex((root / "app.css").read_text(), r"\.user-prompt::before\s*\{\s*display:\s*none")

    def test_all_display_enums_have_translations(self) -> None:
        groups = {
            "permissions": ("ask", "accept_edits", "plan", "full"),
            "models.effort": ("low", "medium", "high", "xhigh"),
            "tasks.status": ("waiting", "disabled", "queued", "running", "completed", "failed",
                             "canceled", "cancelled", "abandoned", "unknown"),
            "approval.risk": ("overwrite", "recursiveDelete", "sudo", "remoteScript", "format",
                              "diskWrite", "permissions", "redirect"),
        }
        for locale in LOCALES:
            catalog = _catalog(locale)
            for prefix, values in groups.items():
                for value in values:
                    self.assertIn(f"{prefix}.{value}", catalog)
        self.assertEqual(_catalog("zh_CN")["permissions.accept_edits"], "允许编辑")
        self.assertEqual(_catalog("zh_TW")["permissions.accept_edits"], "允許編輯")
