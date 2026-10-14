"""Host-facing tray facade: pick a backend, degrade loudly, forward updates.

A missing tray is normal - GNOME without the AppIndicator extension, or any
headless session - so this never raises. It reports unavailability once and the
host carries on without a tray icon.
"""

from __future__ import annotations

import sys
from typing import Callable, Sequence

from PyQt6.QtGui import QIcon

from app.desktop.Text import t

from app.desktop.tray.Factory import selectTrayBackend
from app.desktop.tray.TrayBackend import TrayBackend, TrayEntry


class Tray:
    def __init__(
        self,
        icon: QIcon,
        tooltip: str,
        menu: Sequence[TrayEntry],
        on_activate: Callable[[], None] | None = None,
        backend: TrayBackend | None = None,
    ) -> None:
        self._backend = backend or selectTrayBackend()
        try:
            self._available = self._backend.isAvailable()
        except Exception:
            self._available = False
        if self._available:
            self._backend.start(icon, tooltip, menu, on_activate)
        else:
            hint_key = self._backend.unavailableHintKey
            print(
                t("tray.unavailable",
                  backend=self._backend.name,
                  hint=t(hint_key) if hint_key else ""),
                file=sys.stderr,
            )

    @property
    def available(self) -> bool:
        return self._available

    @property
    def backendName(self) -> str:
        return self._backend.name

    def updateMenu(self, menu: Sequence[TrayEntry]) -> None:
        if self._available:
            self._backend.setMenu(menu)

    def updateTooltip(self, tooltip: str) -> None:
        if self._available:
            self._backend.setTooltip(tooltip)

    def notify(self, title: str, body: str) -> None:
        if self._available:
            self._backend.showMessage(title, body)

    def shutdown(self) -> None:
        if self._available:
            self._backend.shutdown()
            self._available = False
