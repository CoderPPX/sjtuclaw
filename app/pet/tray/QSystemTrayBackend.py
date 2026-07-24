"""Shared QSystemTrayIcon-based tray logic.

Qt's ``QSystemTrayIcon`` speaks StatusNotifierItem (SNI) on Linux; on KDE it is
native, on GNOME it works when the AppIndicator/KStatusNotifierItem shell
extension is enabled, and on Windows it uses Shell_NotifyIcon. KDE and GNOME
backends inherit this and differ only in name + availability hint.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from app.pet.tray.TrayBackend import TrayBackend


class QSystemTrayBackendBase(TrayBackend):
    _name: str = "QSystemTrayIcon"
    unavailable_hint: str = ""

    def __init__(self) -> None:
        self._tray: QSystemTrayIcon | None = None
        self._toggle_action = None
        self._on_toggle: Callable[[], None] = lambda: None

    @property
    def name(self) -> str:
        return self._name

    def isAvailable(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def start(
        self,
        icon: QIcon,
        on_toggle: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_toggle = on_toggle
        self._tray = QSystemTrayIcon(icon)
        menu = QMenu()
        self._toggle_action = menu.addAction("隐藏宠物")
        self._toggle_action.triggered.connect(on_toggle)
        menu.addAction("设置…", on_settings)
        menu.addSeparator()
        menu.addAction("退出", on_quit)
        self._tray.setContextMenu(menu)
        self._tray.setToolTip("SJTUClaw 桌宠")
        self._tray.activated.connect(self._onActivated)
        self._tray.show()

    def _onActivated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_toggle()

    def setVisibility(self, pet_visible: bool) -> None:
        if self._toggle_action is not None:
            self._toggle_action.setText("隐藏宠物" if pet_visible else "显示宠物")
        if self._tray is not None:
            self._tray.setToolTip("SJTUClaw 桌宠" + ("" if pet_visible else "（已隐藏）"))

    def showMessage(self, title: str, body: str) -> None:
        if self._tray is not None and QSystemTrayIcon.supportsMessages():
            self._tray.showMessage(
                title, body, QSystemTrayIcon.MessageSeverity.Information, 3000
            )

    def shutdown(self) -> None:
        if self._tray is not None:
            self._tray.hide()
            self._tray = None
