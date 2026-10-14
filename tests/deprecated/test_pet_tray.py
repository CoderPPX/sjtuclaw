"""Pet settings persistence and the pet's tray menu.

The tray backend itself is covered by tests/test_desktop_tray.py; the pet only
contributes a menu and an icon here.
"""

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

from app.desktop.tray.Tray import Tray  # noqa: E402
from app.desktop.tray.TrayBackend import TrayItem  # noqa: E402
from PyQt6.QtGui import QIcon  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from app.pet.PetConfig import (  # noqa: E402
    PetSettings,
    loadPetSettings,
    savePetSettings,
)
from tests.test_desktop_tray import _FakeBackend, useLocale  # noqa: E402


class PetConfigTest(unittest.TestCase):
    def test_defaults_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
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


def _labels(entries) -> list[str]:
    return [item.label for item in entries if isinstance(item, TrayItem)]


class PetTrayMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # makePetIcon() renders a QWidget, which needs a QApplication.
        cls.app = QApplication.instance() or QApplication([])
        # The labels come from the locale catalogs; pin one so the assertions do
        # not depend on the developer's config/webgui.json.
        cls._locale = useLocale("zh_CN")
        cls._locale.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._locale.__exit__(None, None, None)

    def _controllerWith(self, backend: _FakeBackend):
        from app.pet import TrayController as module
        with mock.patch.object(module, "makePetIcon", return_value=QIcon()), \
             mock.patch.object(module, "Tray",
                               lambda **kw: Tray(backend=backend, **kw)):
            return module.TrayController(
                on_toggle=lambda: None,
                on_settings=lambda: None,
                on_quit=lambda: None,
            )

    def test_visibility_switches_the_toggle_label(self) -> None:
        backend = _FakeBackend()
        controller = self._controllerWith(backend)
        _, _, menu, _ = backend.started[0]
        self.assertEqual(_labels(menu), ["隐藏宠物", "设置…", "退出"])

        controller.updateVisibility(False)
        self.assertEqual(_labels(backend.menus[-1]),
                         ["显示宠物", "设置…", "退出"])
        self.assertEqual(backend.tooltips[-1], "SJTUClaw 桌宠（已隐藏）")

        controller.updateVisibility(True)
        self.assertEqual(_labels(backend.menus[-1]),
                         ["隐藏宠物", "设置…", "退出"])


if __name__ == "__main__":
    unittest.main()
