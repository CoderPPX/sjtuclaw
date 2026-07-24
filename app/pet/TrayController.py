"""Tray controller: selects the platform backend and wires tray actions.

If the selected backend is unavailable (GNOME/Win32/macOS TODO stubs, or no SNI
host), the controller logs and silently falls back - the pet window's right-
click menu still provides settings/quit.
"""

from __future__ import annotations

import sys
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QApplication, QStyle

from app.pet.PetSprite import PetSprite
from app.pet.tray.factory import selectTrayBackend


def makePetIcon(size: int = 64) -> QIcon:
    """Render the mascot to a pixmap for the tray icon (self-contained)."""
    try:
        sprite = PetSprite()
        sprite.setFixedSize(size, size)
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        sprite.render(pixmap)
        if not pixmap.isNull():
            return QIcon(pixmap)
    except Exception:
        pass
    return QApplication.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)


class TrayController:
    def __init__(
        self,
        on_toggle: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._backend = selectTrayBackend()
        self._available = False
        try:
            self._available = self._backend.isAvailable()
        except Exception:
            self._available = False
        if self._available:
            self._backend.start(makePetIcon(), on_toggle, on_settings, on_quit)
        else:
            hint = getattr(self._backend, "unavailable_hint", "")
            print(
                f"[pet] 托盘后端 '{self._backend.name}' 不可用或未实现。{hint}"
                " 回退到宠物窗口右键菜单（设置/退出）。",
                file=sys.stderr,
            )

    @property
    def available(self) -> bool:
        return self._available

    @property
    def backendName(self) -> str:
        return self._backend.name

    def updateVisibility(self, pet_visible: bool) -> None:
        if self._available:
            self._backend.setVisibility(pet_visible)

    def showMessage(self, title: str, body: str) -> None:
        if self._available:
            self._backend.showMessage(title, body)

    def shutdown(self) -> None:
        if self._available:
            self._backend.shutdown()
