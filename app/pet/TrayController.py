"""Tray controller: the pet's menu, on the shared desktop tray backend.

Availability and the fallback message live in ``app.desktop.tray.Tray``; when
there is no tray the pet window's right-click menu still offers settings/quit.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QApplication, QStyle

from app.desktop.Text import t
from app.desktop.tray.Tray import Tray
from app.desktop.tray.TrayBackend import TrayEntry, TrayItem, TraySeparator
from app.pet.PetSprite import PetSprite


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
        self._on_toggle = on_toggle
        self._on_settings = on_settings
        self._on_quit = on_quit
        self._tray = Tray(
            icon=makePetIcon(),
            tooltip=t("pet.tooltip"),
            menu=self._menu(True),
            on_activate=on_toggle,
        )

    def _menu(self, pet_visible: bool) -> list[TrayEntry]:
        return [
            TrayItem(t("pet.hide") if pet_visible else t("pet.show"), self._on_toggle),
            TrayItem(t("pet.settings"), self._on_settings),
            TraySeparator(),
            TrayItem(t("tray.quit"), self._on_quit),
        ]

    @property
    def available(self) -> bool:
        return self._tray.available

    @property
    def backendName(self) -> str:
        return self._tray.backendName

    def updateVisibility(self, pet_visible: bool) -> None:
        self._tray.updateMenu(self._menu(pet_visible))
        self._tray.updateTooltip(
            t("pet.tooltip" if pet_visible else "pet.tooltipHidden")
        )

    def showMessage(self, title: str, body: str) -> None:
        self._tray.notify(title, body)

    def shutdown(self) -> None:
        self._tray.shutdown()
