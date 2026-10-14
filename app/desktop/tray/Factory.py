"""Pick the tray profile for the current platform and desktop environment.

Only one backend exists (``QSystemTrayBackend``); what varies per platform is the
name it reports and the advice it prints when the platform has no usable tray.
Those differences are data, not classes, which keeps the routing testable
without a QApplication.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from app.desktop.tray.QSystemTrayBackend import QSystemTrayBackend


@dataclass(frozen=True)
class TrayProfile:
    #: Technical identifier (a DE name and a mechanism), deliberately not translated.
    name: str
    #: Catalog key for the advice shown when no tray exists.
    hint_key: str = ""


def trayProfileFor(sysPlatform: str, desktopEnv: str) -> TrayProfile:
    """Map a platform + $XDG_CURRENT_DESKTOP pair onto a tray profile."""
    if sysPlatform == "win32":
        return TrayProfile("Windows (Shell_NotifyIcon)")
    if sysPlatform == "darwin":
        return TrayProfile("macOS (menu bar)")
    env = desktopEnv.upper()
    if "GNOME" in env:
        return TrayProfile("GNOME (StatusNotifierItem)", "tray.gnomeHint")
    if "KDE" in env:
        return TrayProfile("KDE Plasma (StatusNotifierItem)")
    return TrayProfile("Linux (StatusNotifierItem)")


def selectTrayBackend() -> QSystemTrayBackend:
    profile = trayProfileFor(sys.platform, os.environ.get("XDG_CURRENT_DESKTOP", ""))
    return QSystemTrayBackend(profile.name, profile.hint_key)
