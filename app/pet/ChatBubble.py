"""Chat popup for the desktop pet: input + streaming assistant response.

Calls back into PetApp (which runs AgentRuntime.runStream on a QThread) and
appends streamed deltas to a QTextBrowser. Ctrl+Enter sends.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTextBrowser,
    QVBoxLayout, QWidget,
)


class InputBox(QPlainTextEdit):
    """Multi-line input; Ctrl+Enter emits submitted(text)."""

    submitted = pyqtSignal(str)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            text = self.toPlainText().strip()
            if text:
                self.submitted.emit(text)
                self.clear()
            return
        super().keyPressEvent(event)


class ChatBubble(QWidget):
    def __init__(self, on_send: Callable[[str], None]) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setWindowTitle("SJTUClaw 桌宠")
        self.resize(380, 440)

        layout = QVBoxLayout(self)
        self._output = QTextBrowser()
        self._output.setOpenExternalLinks(True)
        self._hint = QLabel("Ctrl+Enter 发送 · 复用同一 session")
        self._input = InputBox()
        self._input.setPlaceholderText("输入消息，Ctrl+Enter 发送…")
        self._send_btn = QPushButton("发送")

        layout.addWidget(self._output, 1)
        layout.addWidget(self._input)
        row = QHBoxLayout()
        row.addWidget(self._hint)
        row.addStretch(1)
        row.addWidget(self._send_btn)
        layout.addLayout(row)

        self._on_send = on_send
        self._send_btn.clicked.connect(self._send)
        self._input.submitted.connect(self._send)
        self._busy = False

    def appendUser(self, text: str) -> None:
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(f"\n你：{text}\n\n")

    def appendDelta(self, text: str) -> None:
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)

    def finishTurn(self) -> None:
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText("\n")
        self._busy = False

    def appendError(self, message: str) -> None:
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(f"\n[出错] {message}\n")
        self._busy = False

    def setBusy(self, busy: bool) -> None:
        self._busy = busy
        self._send_btn.setEnabled(not busy)
        self._input.setEnabled(not busy)

    def isBusy(self) -> bool:
        return self._busy

    def _send(self) -> None:
        if self._busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self.appendUser(text)
        self.setBusy(True)
        self._on_send(text)
