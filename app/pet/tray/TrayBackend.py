"""Abstract system-tray backend, implemented per desktop environment.

Concrete backends live in sibling modules (KdeTrayBackend implemented;
Gnome/Win32/Macos are TODO stubs). ``factory.selectTrayBackend`` picks one.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

from PyQt6.QtGui import QIcon


class TrayBackend(ABC):
    """A desktop-environment-specific system tray."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable backend name (e.g. 'KDE Plasma (QSystemTrayIcon)')."""

    @abstractmethod
    def isAvailable(self) -> bool:
        """True if this backend can show a tray on the current system."""

    @abstractmethod
    def start(
        self,
        icon: QIcon,
        on_toggle: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        """Create and show the tray icon + menu. Wire the three actions."""

    @abstractmethod
    def setVisibility(self, pet_visible: bool) -> None:
        """Update menu label / tooltip to reflect pet visibility."""

    @abstractmethod
    def showMessage(self, title: str, body: str) -> None:
        """Show a balloon/notification (best-effort)."""

    @abstractmethod
    def shutdown(self) -> None:
        """Hide and release the tray icon."""
