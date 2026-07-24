"""Select a tray backend for the current desktop environment."""

from __future__ import annotations

import os
import sys

from app.pet.tray.TrayBackend import TrayBackend


def selectTrayBackend() -> TrayBackend:
    """Return the tray backend matching the current platform/DE.

    KDE Plasma (or any Linux without a matched TODO backend) gets the
    implemented ``KdeTrayBackend``; GNOME/Win32/macOS return their TODO stubs
    (``isAvailable() == False``), so the controller falls back to the pet
    window's right-click menu.
    """
    if sys.platform == "win32":
        from app.pet.tray.Win32TrayBackend import Win32TrayBackend
        return Win32TrayBackend()
    if sys.platform == "darwin":
        from app.pet.tray.MacosTrayBackend import MacosTrayBackend
        return MacosTrayBackend()

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if "GNOME" in desktop:
        from app.pet.tray.GnomeTrayBackend import GnomeTrayBackend
        return GnomeTrayBackend()
    # KDE Plasma or unmatched Linux: use the implemented backend.
    from app.pet.tray.KdeTrayBackend import KdeTrayBackend
    return KdeTrayBackend()
