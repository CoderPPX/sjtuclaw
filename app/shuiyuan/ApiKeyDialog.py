"""PyQt6 dialog to acquire a Shuiyuan Discourse User API Key.

Flow: click "获取 Key" -> RSA key gen + browser opens Shuiyuan auth page ->
user authorizes -> pastes encrypted response -> "解密并保存" -> config/shuiyuan.json.

Run: python -m app.shuiyuan
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)

from agent.integrations.shuiyuan.ApiKeyFlow import (
    ApiKeyFlowError, ApiKeyRequest, completeRequest, openInBrowser, prepareRequest,
)
from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig, loadShuiyuanConfig, saveShuiyuanConfig


class ApiKeyDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("水源 API Key 获取")
        self.resize(500, 400)
        self._request: ApiKeyRequest | None = None
        self._config: ShuiyuanConfig = loadShuiyuanConfig()

        layout = QVBoxLayout(self)

        # Status
        self._status = QLabel()
        self._updateStatus()
        layout.addWidget(self._status)

        # Site URL
        site_row = QHBoxLayout()
        site_row.addWidget(QLabel("站点:"))
        self._site_edit = QLineEdit(self._config.site_url)
        site_row.addWidget(self._site_edit)
        layout.addLayout(site_row)

        # Get key button
        self._get_btn = QPushButton("1. 获取 API Key（打开浏览器授权）")
        self._get_btn.clicked.connect(self._onGetKey)
        layout.addWidget(self._get_btn)

        # Paste field
        layout.addWidget(QLabel("2. 将浏览器返回的加密内容粘贴到下方:"))
        self._paste_edit = QPlainTextEdit()
        self._paste_edit.setPlaceholderText("在此粘贴加密响应...")
        self._paste_edit.setEnabled(False)
        layout.addWidget(self._paste_edit)

        # Decrypt button
        self._decrypt_btn = QPushButton("3. 解密并保存到 config/shuiyuan.json")
        self._decrypt_btn.clicked.connect(self._onDecrypt)
        self._decrypt_btn.setEnabled(False)
        layout.addWidget(self._decrypt_btn)

    def _updateStatus(self) -> None:
        if self._config.hasApiKey:
            self._status.setText("✓ API Key 已配置 (可关闭此窗口)")
            self._status.setStyleSheet("color: green;")
        else:
            self._status.setText("✗ API Key 未配置，请按下方步骤获取")
            self._status.setStyleSheet("color: red;")

    def _onGetKey(self) -> None:
        site_url = self._site_edit.text().strip()
        if not site_url:
            QMessageBox.warning(self, "缺少站点", "请填写站点 URL")
            return
        try:
            self._request = prepareRequest(
                application_name="SJTUClaw",
                site_url=site_url,
                scopes=["read", "write"],
            )
        except ApiKeyFlowError as e:
            QMessageBox.critical(self, "错误", str(e))
            return
        openInBrowser(self._request)
        self._paste_edit.setEnabled(True)
        self._decrypt_btn.setEnabled(True)
        self._paste_edit.setFocus()
        QMessageBox.information(
            self, "浏览器已打开",
            "请在浏览器中完成水源授权，然后将返回的加密内容粘贴到下方文本框。",
        )

    def _onDecrypt(self) -> None:
        if self._request is None:
            QMessageBox.warning(self, "提示", "请先点击「获取 API Key」")
            return
        payload = self._paste_edit.toPlainText().strip()
        if not payload:
            QMessageBox.warning(self, "提示", "请粘贴加密响应内容")
            return
        try:
            result = completeRequest(self._request, payload)
        except ApiKeyFlowError as e:
            QMessageBox.critical(self, "解密失败", str(e))
            return
        # Save
        self._config.api_key = result.key
        self._config.client_id = result.client_id
        self._config.site_url = self._site_edit.text().strip()
        if not self._config.api_username:
            self._config.api_username = ""
        saveShuiyuanConfig(self._config)
        self._updateStatus()
        QMessageBox.information(self, "成功", "API Key 已保存到 config/shuiyuan.json")
        self._paste_edit.clear()
        self._paste_edit.setEnabled(False)
        self._decrypt_btn.setEnabled(False)
