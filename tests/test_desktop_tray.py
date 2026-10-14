"""Desktop tray: platform routing, the menu spec, the degrading facade, and
the shell's own config file.

``QSystemTrayIcon.isSystemTrayAvailable()`` segfaults on the offscreen QPA, so
these tests drive a fake backend and never touch the real one.

Every assertion about translated text pins the locale with ``useLocale`` instead
of trusting ``config/webgui.json`` on the developer's machine.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Callable, Iterator, Sequence
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMenu  # noqa: E402

from app.desktop.Config import (  # noqa: E402
    DesktopConfig,
    loadDesktopConfig,
    saveDesktopConfig,
)
from app.desktop.tray.Factory import (  # noqa: E402
    QSystemTrayBackend,
    selectTrayBackend,
    trayProfileFor,
)
from app.desktop.tray.QSystemTrayBackend import (  # noqa: E402
    MenuState,
    syncTrayMenu,
)
from app.desktop.tray.Tray import Tray  # noqa: E402
from app.desktop.tray.TrayBackend import (  # noqa: E402
    TrayBackend,
    TrayEntry,
    TrayItem,
    TraySeparator,
)


@contextlib.contextmanager
def useLocale(locale: str) -> Iterator[None]:
    """Pin the desktop shell's translation locale for the duration of a test."""
    with mock.patch("app.desktop.Text.desktopLocale", return_value=locale):
        yield


class _FakeBackend(TrayBackend):
    """Records what the facade asked for; never touches Qt."""

    def __init__(
        self,
        available: bool = True,
        name: str = "Fake",
        hint_key: str = "",
    ) -> None:
        self._available = available
        self._name = name
        self._hint_key = hint_key
        self.started: list = []
        self.menus: list[Sequence[TrayEntry]] = []
        self.tooltips: list[str] = []
        self.messages: list[tuple[str, str]] = []
        self.shutdowns = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def unavailableHintKey(self) -> str:
        return self._hint_key

    def isAvailable(self) -> bool:
        return self._available

    def start(self, icon, tooltip, menu, on_activate=None) -> None:
        self.started.append((icon, tooltip, list(menu), on_activate))

    def setMenu(self, menu) -> None:
        self.menus.append(list(menu))

    def setTooltip(self, tooltip: str) -> None:
        self.tooltips.append(tooltip)

    def showMessage(self, title: str, body: str) -> None:
        self.messages.append((title, body))

    def shutdown(self) -> None:
        self.shutdowns += 1


def _menu() -> list[TrayEntry]:
    return [
        TrayItem("Show window", lambda: None),
        TrayItem("Minimize to tray on close", lambda: None, checkable=True, checked=True),
        TraySeparator(),
        TrayItem("Quit", lambda: None),
    ]


class TrayProfileTest(unittest.TestCase):
    def test_windows_and_macos_route_by_platform(self) -> None:
        self.assertIn("Windows", trayProfileFor("win32", "").name)
        self.assertIn("macOS", trayProfileFor("darwin", "").name)

    def test_gnome_carries_the_appindicator_hint(self) -> None:
        profile = trayProfileFor("linux", "ubuntu:GNOME")
        self.assertIn("GNOME", profile.name)
        self.assertEqual(profile.hint_key, "tray.gnomeHint")

    def test_kde_and_unknown_linux(self) -> None:
        self.assertIn("KDE", trayProfileFor("linux", "KDE").name)
        self.assertEqual(trayProfileFor("linux", "X-Cinnamon").name,
                         "Linux (StatusNotifierItem)")

    def test_desktop_env_is_case_insensitive(self) -> None:
        self.assertIn("GNOME", trayProfileFor("linux", "gnome").name)

    def test_selectTrayBackend_uses_the_environment(self) -> None:
        with mock.patch.object(sys, "platform", "linux"):
            with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
                backend = selectTrayBackend()
        self.assertIsInstance(backend, QSystemTrayBackend)
        self.assertIn("GNOME", backend.name)
        self.assertEqual(backend.unavailableHintKey, "tray.gnomeHint")


class TrayFacadeTest(unittest.TestCase):
    def test_start_forwards_icon_tooltip_and_menu(self) -> None:
        backend = _FakeBackend()
        tray = Tray(None, "SJTUClaw Desktop", _menu(), on_activate=lambda: None,
                    backend=backend)
        self.assertTrue(tray.available)
        icon, tooltip, menu, on_activate = backend.started[0]
        self.assertIsNone(icon)
        self.assertEqual(tooltip, "SJTUClaw Desktop")
        self.assertEqual(len(menu), 4)
        self.assertTrue(menu[2].__class__ is TraySeparator)
        self.assertTrue(menu[1].checkable and menu[1].checked)
        self.assertTrue(callable(on_activate))

    def test_unavailable_backend_degrades_without_starting(self) -> None:
        backend = _FakeBackend(available=False, name="GNOME (StatusNotifierItem)",
                               hint_key="tray.gnomeHint")
        stderr = io.StringIO()
        with useLocale("en"), contextlib.redirect_stderr(stderr):
            tray = Tray(None, "t", _menu(), backend=backend)
        self.assertFalse(tray.available)
        self.assertEqual(backend.started, [])
        # Every later call must be a no-op rather than an exception.
        tray.updateMenu(_menu())
        tray.updateTooltip("x")
        tray.notify("a", "b")
        tray.shutdown()
        self.assertEqual((backend.menus, backend.tooltips, backend.messages,
                          backend.shutdowns), ([], [], [], 0))
        report = stderr.getvalue()
        self.assertIn("No system tray available", report)
        self.assertIn("GNOME (StatusNotifierItem)", report)
        self.assertIn("AppIndicator", report)

    def test_degradation_report_follows_the_locale(self) -> None:
        backend = _FakeBackend(available=False, name="Fake", hint_key="tray.gnomeHint")
        english = io.StringIO()
        with useLocale("en"), contextlib.redirect_stderr(english):
            Tray(None, "t", _menu(), backend=backend)
        chinese = io.StringIO()
        with useLocale("zh_CN"), contextlib.redirect_stderr(chinese):
            Tray(None, "t", _menu(), backend=backend)
        self.assertIn("托盘不可用", chinese.getvalue())
        self.assertNotEqual(english.getvalue(), chinese.getvalue())

    def test_backend_without_a_hint_still_reports(self) -> None:
        backend = _FakeBackend(available=False, name="Windows (Shell_NotifyIcon)")
        stderr = io.StringIO()
        with useLocale("en"), contextlib.redirect_stderr(stderr):
            Tray(None, "t", _menu(), backend=backend)
        self.assertIn("Windows (Shell_NotifyIcon)", stderr.getvalue())
        self.assertNotIn("{hint}", stderr.getvalue())

    def test_updates_forward_and_shutdown_stops_them(self) -> None:
        backend = _FakeBackend()
        tray = Tray(None, "t", _menu(), backend=backend)
        tray.updateMenu(_menu())
        tray.updateTooltip("SJTUClaw Desktop (hidden)")
        tray.notify("Background task", "Finished")
        self.assertEqual(len(backend.menus), 1)
        self.assertEqual(backend.tooltips, ["SJTUClaw Desktop (hidden)"])
        self.assertEqual(backend.messages, [("Background task", "Finished")])
        tray.shutdown()
        self.assertEqual(backend.shutdowns, 1)
        self.assertFalse(tray.available)
        tray.notify("ignored", "after shutdown")
        self.assertEqual(backend.messages, [("Background task", "Finished")])


class TrayMenuSyncTest(unittest.TestCase):
    """The D-Bus menu only survives an update if its actions are never replaced.

    Qt numbers menu actions as they are created and the shell caches those
    numbers; a rebuilt menu renumbers them and the shell's clicks land nowhere.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _spec(labels: Sequence[str], *, checked: bool = False,
              hooks: dict[int, Callable[[], None]] | None = None) -> list[TrayEntry]:
        hooks = hooks or {}
        return [
            TraySeparator() if label == "" else TrayItem(
                label, hooks.get(index, lambda: None),
                checkable=label.startswith("toggle"), checked=checked,
            )
            for index, label in enumerate(labels)
        ]

    def test_update_keeps_the_same_qaction_objects(self) -> None:
        menu, state = QMenu(), MenuState()
        syncTrayMenu(menu, state, self._spec(["Show", "toggle close", ""]))
        first = list(state.actions)
        syncTrayMenu(menu, state, self._spec(["Hide", "toggle close", ""]))
        self.assertEqual(list(state.actions), first)
        self.assertEqual([a.text() for a in menu.actions()], ["Hide", "toggle close", ""])

    def test_click_fires_the_current_callback_not_the_first_one(self) -> None:
        menu, state = QMenu(), MenuState()
        fired: list[str] = []
        syncTrayMenu(menu, state, self._spec(["Quit"], hooks={0: lambda: fired.append("old")}))
        syncTrayMenu(menu, state, self._spec(["Quit"], hooks={0: lambda: fired.append("new")}))
        state.actions[0].trigger()
        self.assertEqual(fired, ["new"])

    def test_tailing_updates_preserve_existing_ids(self) -> None:
        menu, state = QMenu(), MenuState()
        syncTrayMenu(menu, state, self._spec(["One"]))
        keeper = state.actions[0]
        syncTrayMenu(menu, state, self._spec(["One", "Two", "Three"]))
        self.assertEqual(len(menu.actions()), 3)
        self.assertIs(state.actions[0], keeper)
        syncTrayMenu(menu, state, self._spec(["One"]))
        self.assertEqual([a.text() for a in menu.actions()], ["One"])
        self.assertIs(state.actions[0], keeper)

    def test_checkable_and_checked_follow_the_spec(self) -> None:
        menu, state = QMenu(), MenuState()
        syncTrayMenu(menu, state, self._spec(["toggle opt"], checked=False))
        action = state.actions[0]
        self.assertTrue(action.isCheckable())
        self.assertFalse(action.isChecked())
        syncTrayMenu(menu, state, self._spec(["toggle opt"], checked=True))
        self.assertTrue(action.isChecked())

    def test_separator_is_not_turned_into_an_item(self) -> None:
        menu, state = QMenu(), MenuState()
        syncTrayMenu(menu, state, self._spec(["A", "", "B"]))
        self.assertTrue(state.actions[1].isSeparator())
        self.assertFalse(state.actions[1].isCheckable())

    def test_structural_change_rebuilds(self) -> None:
        menu, state = QMenu(), MenuState()
        syncTrayMenu(menu, state, self._spec(["A", "B"]))
        before = list(state.actions)
        syncTrayMenu(menu, state, self._spec(["A", ""]))
        self.assertNotEqual(list(state.actions), before)
        self.assertTrue(state.actions[1].isSeparator())
        self.assertEqual([a.text() for a in menu.actions()], ["A", ""])


class DesktopConfigTest(unittest.TestCase):
    def test_defaults_when_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("app.desktop.Config.CONFIG_PATH", Path(tmp) / "none.json"):
                config = loadDesktopConfig()
        self.assertEqual(config, DesktopConfig(close_to_tray=True, start_hidden=False))

    def test_malformed_file_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desktop.json"
            path.write_text("{not json", encoding="utf-8")
            with mock.patch("app.desktop.Config.CONFIG_PATH", path):
                self.assertEqual(loadDesktopConfig(), DesktopConfig())

    def test_save_then_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desktop.json"
            with mock.patch("app.desktop.Config.CONFIG_PATH", path):
                saved = saveDesktopConfig(close_to_tray=False, start_hidden=True)
                self.assertEqual(saved, DesktopConfig(False, True))
                self.assertEqual(loadDesktopConfig(), saved)
                self.assertEqual(
                    json.loads(path.read_text(encoding="utf-8")),
                    {"close_to_tray": False, "start_hidden": True},
                )

    def test_partial_update_keeps_other_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desktop.json"
            with mock.patch("app.desktop.Config.CONFIG_PATH", path):
                saveDesktopConfig(start_hidden=True)
                self.assertEqual(loadDesktopConfig(), DesktopConfig(True, True))

    def test_unknown_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("app.desktop.Config.CONFIG_PATH", Path(tmp) / "d.json"):
                with self.assertRaises(ValueError):
                    saveDesktopConfig(close_to_tray_typo=True)


if __name__ == "__main__":
    unittest.main()
