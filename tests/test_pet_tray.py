"""Pet tray + settings tests: config persistence, backend factory routing,
TODO backend stubs, and KDE backend instantiation (offscreen)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.pet.PetConfig import (  # noqa: E402
    PET_SETTINGS_PATH, PetSettings, loadPetSettings, savePetSettings,
)
from app.pet.tray.Factory import selectTrayBackend  # noqa: E402
from app.pet.tray.GnomeTrayBackend import GnomeTrayBackend  # noqa: E402
from app.pet.tray.KdeTrayBackend import KdeTrayBackend  # noqa: E402
from app.pet.tray.MacosTrayBackend import MacosTrayBackend  # noqa: E402
from app.pet.tray.Win32TrayBackend import Win32TrayBackend  # noqa: E402


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


class PetConfigTest(unittest.TestCase):
    def test_defaults_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(Path, "is_file", lambda self: False):
                # Force the module path to a non-existent file.
                with mock.patch("app.pet.PetConfig.PET_SETTINGS_PATH", Path(tmp) / "missing.json"):
                    s = loadPetSettings()
                    self.assertTrue(s.always_on_top)
                    self.assertFalse(s.start_in_tray)
                    self.assertEqual(s.approval_mode, "full")
                    self.assertEqual(s.animation_speed, 1.0)

    def test_save_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            with mock.patch("app.pet.PetConfig.PET_SETTINGS_PATH", path):
                savePetSettings(PetSettings(
                    gif_path="/x.gif", always_on_top=False, start_in_tray=True,
                    animation_speed=1.5, approval_mode="ask",
                ))
                s = loadPetSettings()
                self.assertEqual(s.gif_path, "/x.gif")
                self.assertFalse(s.always_on_top)
                self.assertTrue(s.start_in_tray)
                self.assertEqual(s.animation_speed, 1.5)
                self.assertEqual(s.approval_mode, "ask")


class FactoryTest(unittest.TestCase):
    def test_kde_selected_on_kde_desktop(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"}):
            with mock.patch("sys.platform", "linux"):
                self.assertIsInstance(selectTrayBackend(), KdeTrayBackend)

    def test_gnome_selected_on_gnome(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
            with mock.patch("sys.platform", "linux"):
                self.assertIsInstance(selectTrayBackend(), GnomeTrayBackend)

    def test_win32_selected_on_windows(self) -> None:
        with mock.patch("sys.platform", "win32"):
            self.assertIsInstance(selectTrayBackend(), Win32TrayBackend)

    def test_macos_selected_on_darwin(self) -> None:
        with mock.patch("sys.platform", "darwin"):
            self.assertIsInstance(selectTrayBackend(), MacosTrayBackend)

    def test_linux_fallback_is_kde(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, clear=False):
            with mock.patch("sys.platform", "linux"):
                self.assertIsInstance(selectTrayBackend(), KdeTrayBackend)


class TodoBackendsTest(unittest.TestCase):
    def _assertTodo(self, backend) -> None:
        self.assertFalse(backend.isAvailable())
        with self.assertRaises(NotImplementedError):
            backend.start(None, lambda: None, lambda: None, lambda: None)

    def test_win32_todo(self) -> None:
        self._assertTodo(Win32TrayBackend())

    def test_macos_todo(self) -> None:
        self._assertTodo(MacosTrayBackend())

    def test_todo_safe_noops(self) -> None:
        b = GnomeTrayBackend()
        b.setVisibility(True)  # must not raise
        b.showMessage("t", "b")
        b.shutdown()


class KdeBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _qapp()

    def test_instantiation_and_name(self) -> None:
        b = KdeTrayBackend()
        self.assertIn("KDE", b.name)
        # NOTE: isAvailable() calls QSystemTrayIcon.isSystemTrayAvailable(),
        # which segfaults on the offscreen QPA; skip it here (covered by the
        # offscreen smoke script on real sessions it returns True).
        # Safe noops when not started:
        b.setVisibility(True)
        b.showMessage("t", "b")
        b.shutdown()


class GnomeBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _qapp()

    def test_implemented_with_extension_hint(self) -> None:
        b = GnomeTrayBackend()
        self.assertIn("GNOME", b.name)
        # GNOME is now implemented (QSystemTrayIcon via the AppIndicator
        # extension). isAvailable() calls isSystemTrayAvailable(), which
        # segfaults on offscreen - skip it (returns True on a real GNOME
        # session with the extension enabled).
        self.assertIn("AppIndicator", b.unavailable_hint)
        # Safe noops when not started:
        b.setVisibility(True)
        b.showMessage("t", "b")
        b.shutdown()


if __name__ == "__main__":
    unittest.main()
