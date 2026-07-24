"""GNOME tray backend.

GNOME removed the legacy system tray; tray icons appear only when the
``AppIndicator and KStatusNotifierItem Support`` shell extension
(``appindicatorsupport@rgcjonas.gmail.com``) is installed and enabled. With it,
Qt's ``QSystemTrayIcon`` (SNI) works - so this backend reuses
``QSystemTrayBackendBase``. Without the extension, ``isAvailable()`` returns
False and the controller falls back to the pet window's right-click menu,
printing the hint below.

A native ``AppIndicator3`` (gi) implementation is possible if the
``gir1.2-ayatana-appindicator3-0.1`` typelib is installed; it is not needed here
because the extension already provides an SNI host that QSystemTrayIcon uses.
"""

from __future__ import annotations

from app.pet.tray.QSystemTrayBackend import QSystemTrayBackendBase


class GnomeTrayBackend(QSystemTrayBackendBase):
    _name = "GNOME (QSystemTrayIcon via AppIndicator extension)"
    unavailable_hint = (
        "GNOME: 请安装并启用 AppIndicator 扩展 "
        "（gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com）"
        "以显示托盘图标；否则使用宠物窗口右键菜单。"
    )
