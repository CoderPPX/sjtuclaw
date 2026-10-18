"""Standalone Qt view of the same authorization service used by Settings."""
from __future__ import annotations

from collections.abc import Callable
import threading
from typing import Any

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from agent.integrations.shuiyuan.ShuiyuanAuth import ShuiyuanAuth, ShuiyuanAuthError
from app.desktop.Text import t


class _CompletionRelay(QObject):
    completed = pyqtSignal(str, object, str)


class ApiKeyDialog(QDialog):
    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("settings.site.shuiyuan"))
        self.resize(500, 340)
        self._auth = ShuiyuanAuth()
        self._request: dict[str, Any] | None = None
        self._closed = False
        self._relay = _CompletionRelay(self)
        self._relay.completed.connect(self._completed)
        self.finished.connect(self._onClosed)
        layout = QVBoxLayout(self)
        self._status = QLabel(t("settings.auth.configured") if self._auth.status()["configured"] else t("settings.auth.notSignedIn"))
        layout.addWidget(self._status)
        self._get_btn = QPushButton(t("settings.auth.signIn"))
        self._get_btn.clicked.connect(self._onGetKey)
        layout.addWidget(self._get_btn)
        self._open_btn = QPushButton(t("settings.auth.openAuthorization"))
        self._open_btn.clicked.connect(self._openAuthorization)
        self._open_btn.hide()
        layout.addWidget(self._open_btn)
        self._paste_edit = QPlainTextEdit()
        self._paste_edit.setPlaceholderText(t("settings.auth.encryptedResponse"))
        self._paste_edit.setEnabled(False)
        layout.addWidget(self._paste_edit)
        self._error = QLabel()
        self._error.setWordWrap(True)
        layout.addWidget(self._error)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton(t("common.cancel"))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self._decrypt_btn = QPushButton(t("common.save"))
        self._decrypt_btn.clicked.connect(self._onDecrypt)
        self._decrypt_btn.setEnabled(False)
        actions.addWidget(self._decrypt_btn)
        layout.addLayout(actions)

    def _work(self, operation: str, action: Callable[[], Any]) -> None:
        self._get_btn.setEnabled(False)
        self._decrypt_btn.setEnabled(False)
        self._paste_edit.setEnabled(False)
        self._error.clear()
        if operation == "complete":
            self._decrypt_btn.setText(t("settings.auth.verifying"))

        def execute() -> None:
            result: Any = None
            error = ""
            try:
                result = action()
            except ShuiyuanAuthError as exc:
                error = str(exc)
            except Exception:
                error = t("settings.authStartFailed" if operation == "begin" else "settings.saveFailed")
            if self._closed:
                if operation == "begin" and result:
                    self._auth.cancel(result["request_id"])
                return
            try:
                self._relay.completed.emit(operation, result, error)
            except RuntimeError:
                if operation == "begin" and result:
                    self._auth.cancel(result["request_id"])

        threading.Thread(target=execute, daemon=True).start()

    def _onGetKey(self) -> None:
        if self._request:
            self._auth.cancel(self._request["request_id"])
            self._request = None
        self._work("begin", self._auth.begin)

    def _openAuthorization(self) -> None:
        if self._request and not QDesktopServices.openUrl(QUrl(self._request["auth_url"])):
            self._error.setText(t("links.openFailed"))

    def _onDecrypt(self) -> None:
        payload = self._paste_edit.toPlainText().strip()
        if self._request is None or not payload:
            return
        request_id = self._request["request_id"]
        self._work("complete", lambda: self._auth.complete(request_id, payload))

    def _completed(self, operation: str, result: Any, error: str) -> None:
        if self._closed:
            if operation == "begin" and result:
                self._auth.cancel(result["request_id"])
            return
        self._get_btn.setEnabled(True)
        self._decrypt_btn.setText(t("common.save"))
        if error:
            self._error.setText(error)
        elif operation == "begin":
            self._request = result
            self._open_btn.show()
            self._openAuthorization()
        else:
            self._request = None
            self._status.setText(t("settings.auth.signedIn"))
            self._paste_edit.clear()
            self._open_btn.hide()
        self._paste_edit.setEnabled(self._request is not None)
        self._decrypt_btn.setEnabled(self._request is not None)

    def _onClosed(self, _result: int) -> None:
        self._closed = True
        if self._request:
            self._auth.cancel(self._request["request_id"])
            self._request = None
