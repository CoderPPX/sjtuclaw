"""Win32 tray backend (TODO).

Implementation plan: reuse ``QSystemTrayIcon`` (which uses Shell_NotifyIcon on
Windows) or a native ``ctypes`` Shell_NotifyIcon implementation with balloon
notifications. Not implemented yet - see ``TODO.md``.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtGui import QIcon

from app.pet.tray.TrayBackend import TrayBackend


class Win32TrayBackend(TrayBackend):
    @property
    def name(self) -> str:
        return "Win32 (TODO)"

    def isAvailable(self) -> bool:
        return False

    def start(self, icon: QIcon, on_toggle: Callable[[], None],
              on_settings: Callable[[], None], on_quit: Callable[[], None]) -> None:
        raise NotImplementedError(
            "Win32 tray backend not implemented; see app/pet/tray/TODO.md"
        )

    def setVisibility(self, pet_visible: bool) -> None:
        pass

    def showMessage(self, title: str, body: str) -> None:
        pass

    def shutdown(self) -> None:
        pass
