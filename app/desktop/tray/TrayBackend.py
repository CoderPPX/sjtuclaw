"""Backend-neutral system-tray contract.

The menu is a declarative spec rather than a fixed set of callbacks so one
backend can serve any host: the desktop shell offers show/hide plus a
close-to-tray toggle, and a different host would need something else entirely.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Sequence

from PyQt6.QtGui import QIcon


@dataclass(frozen=True)
class TrayItem:
    """One clickable tray-menu entry."""

    label: str
    on_trigger: Callable[[], None] | None = None
    checkable: bool = False
    checked: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class TraySeparator:
    """A visual divider in the tray menu."""


TrayEntry = TrayItem | TraySeparator


class TrayBackend(ABC):
    """A platform-specific way of putting an icon in the system tray."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable backend identity, surfaced in diagnostics."""

    @property
    def unavailableHintKey(self) -> str:
        """Catalog key for the advice shown when this platform has no tray."""
        return ""

    @abstractmethod
    def isAvailable(self) -> bool:
        """Whether this platform actually has a tray to put an icon in."""

    @abstractmethod
    def start(
        self,
        icon: QIcon,
        tooltip: str,
        menu: Sequence[TrayEntry],
        on_activate: Callable[[], None] | None = None,
    ) -> None:
        """Show the icon. ``on_activate`` fires on a plain click."""

    @abstractmethod
    def setMenu(self, menu: Sequence[TrayEntry]) -> None:
        """Replace the menu, e.g. after a checkable item changes state."""

    @abstractmethod
    def setTooltip(self, tooltip: str) -> None:
        """Update the hover text."""

    @abstractmethod
    def showMessage(self, title: str, body: str) -> None:
        """Best-effort balloon/notification; a no-op where unsupported."""

    @abstractmethod
    def shutdown(self) -> None:
        """Hide the icon and release everything it owns."""
