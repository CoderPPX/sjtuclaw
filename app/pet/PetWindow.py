"""Frameless transparent always-on-top window hosting the pet sprite.

Left-click toggles the chat bubble; left-drag moves the pet (Wayland uses
``startSystemMove``, X11 uses ``move()``); right-click opens a context menu.
``Qt.Tool`` keeps it off the taskbar.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt, QPoint, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QMenu, QWidget

from app.pet.PetSprite import PetSprite


class PetWindow(QWidget):
    # Emitted with the pet's new top-left after a drag ends (X11 move() or
    # Wayland startSystemMove), so PetApp can persist the position.
    moved = pyqtSignal(QPoint)

    def __init__(
        self,
        on_click: Callable[[], None],
        on_menu_action: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(120, 120)
        self._sprite = PetSprite(self)

        self._on_click = on_click
        self._on_menu_action = on_menu_action
        self._press_pos = None
        self._drag_offset = None
        self._pressed = False

    def setStatus(self, status: str) -> None:
        self._sprite.setStatus(status)

    def setAlwaysOnTop(self, on_top: bool) -> None:
        flags = self.windowFlags()
        if on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        if self.isVisible():
            self.show()

    def setAnimationSpeed(self, speed: float) -> None:
        self._sprite.setSpeed(speed)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._pressed = True
            # Wayland: let the compositor drive the drag; X11: drag via move().
            if QGuiApplication.platformName() == "wayland":
                wh = self.windowHandle()
                if wh is not None:
                    wh.startSystemMove()
            else:
                self._drag_offset = (
                    event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                )
        elif event.button() == Qt.MouseButton.RightButton:
            self._showMenu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            moved = (
                (event.globalPosition().toPoint() - self._press_pos).manhattanLength() > 5
                if self._press_pos is not None
                else True
            )
            if not moved:
                self._on_click()
            else:
                self.moved.emit(self.pos())
        self._pressed = False
        self._press_pos = None
        self._drag_offset = None

    def _showMenu(self, pos) -> None:
        menu = QMenu(self)
        menu.addAction("新会话", lambda: self._on_menu_action("new"))
        menu.addAction("切换/查看会话", lambda: self._on_menu_action("info"))
        menu.addAction("设置…", lambda: self._on_menu_action("settings"))
        menu.addSeparator()
        menu.addAction("退出", lambda: self._on_menu_action("quit"))
        menu.exec(pos)
