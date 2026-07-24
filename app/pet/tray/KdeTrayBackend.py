"""KDE Plasma tray backend.

Uses ``QSystemTrayIcon`` (SNI via KStatusNotifierItem on KDE). Logic lives in
``QSystemTrayBackendBase``; this only sets the name.
"""

from __future__ import annotations

from app.pet.tray.QSystemTrayBackend import QSystemTrayBackendBase


class KdeTrayBackend(QSystemTrayBackendBase):
    _name = "KDE Plasma (QSystemTrayIcon)"
