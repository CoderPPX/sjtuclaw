"""macOS tray backend (TODO).

Implementation plan: ``QSystemTrayIcon`` on macOS appears as a menu-bar item;
adapt the icon to a template (monochrome) image and handle high-DPI. Not
implemented yet - see ``TODO.md``.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtGui import QIcon

from app.pet.tray.TrayBackend import TrayBackend


class MacosTrayBackend(TrayBackend):
    @property
    def name(self) -> str:
        return "macOS (TODO)"

    def isAvailable(self) -> bool:
        return False

    def start(self, icon: QIcon, on_toggle: Callable[[], None],
              on_settings: Callable[[], None], on_quit: Callable[[], None]) -> None:
        raise NotImplementedError(
            "macOS tray backend not implemented; see app/pet/tray/TODO.md"
        )

    def setVisibility(self, pet_visible: bool) -> None:
        pass

    def showMessage(self, title: str, body: str) -> None:
        pass

    def shutdown(self) -> None:
        pass
