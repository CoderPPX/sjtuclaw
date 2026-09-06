"""SJTUClaw Desktop - a thin launcher around the WebServer.

Starts the shared WebServer (app.webserver) on localhost:8000 and embeds
the WebGUI in a PyQt6 QWebEngineView. Before starting, it checks whether
port 8000 is already in use; if so, it warns the user via a Qt dialog and
exits (so two desktop instances never fight over the same port).

The desktop app reuses the same shared Runtime (PydanticAI runner,
SessionManager, tools, skills, scheduler, ...) as the WebServer - it
implements no business logic of its own.
"""

import os
import socket
import sys
import threading
import time

import uvicorn

# Allow `python app/webgui/__main__.py` (script mode) to resolve the
# `app` / `agent` packages the same way `python -m app.webgui` would.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# ── IME bootstrap (must run BEFORE QApplication is created) ──────────
# The pip PyQt6-Qt6 wheel bundles Qt 6.11.x whose platforminputcontexts
# dir ships only libcompose + libibus - NO fcitx plugin. The system
# fcitx5 plugin (built for the system Qt) is ABI-incompatible and won't
# load. So with QT_IM_MODULE=fcitx, Qt silently falls back to the X11
# dead-key compose context and Chinese (fcitx5) input is impossible.
# Detect that situation and fall back to XIM, which drives fcitx5
# through its XIM frontend (XMODIFIERS=@im=fcitx) using the bundled,
# ABI-compatible compose/xim plugin.
def _ensureImeContext() -> None:
    if os.environ.get("QT_IM_MODULE", "") != "fcitx":
        return
    try:
        from PyQt6.QtCore import QLibraryInfo
        pic = os.path.join(
            QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath),
            "platforminputcontexts",
        )
        has_fcitx = (
            os.path.isdir(pic)
            and any("fcitx" in f.lower() for f in os.listdir(pic))
        )
        if not has_fcitx:
            os.environ["QT_IM_MODULE"] = "xim"
    except Exception:
        pass


_ensureImeContext()

from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QVBoxLayout, QWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QCloseEvent, QColor, QPalette

from agent.sessions.SessionManager import SessionManager

HOST = "127.0.0.1"
PORT = 8000


def desktopBackgroundColor() -> QColor:
    """Return a Chromium backing colour that matches the saved UI theme."""
    try:
        from app.webgui.UiConfig import loadUiConfig
        theme = loadUiConfig("webgui").default_theme
    except Exception:
        theme = "dark"
    return QColor("#f7f7f8" if theme == "light" else "#212121")


def isPortInUse(host: str, port: int, timeout: float = 0.5) -> bool:
    """Return True if a process is already listening on host:port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        # connect_ex returns 0 on a successful connect -> something is there.
        return sock.connect_ex((host, port)) == 0
    finally:
        sock.close()


def waitForServer(host: str, port: int, timeout: float = 10.0) -> bool:
    """Block until something answers on host:port, or timeout elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if isPortInUse(host, port, timeout=0.2):
            return True
        time.sleep(0.1)
    return False


def serveWebServer(session_manager: SessionManager) -> None:
    """Build the shared WebServer app and run uvicorn (blocking; call in a thread)."""
    from app.webserver.Server import createWebServerApp
    app = createWebServerApp(session_manager, None, dev=False)
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


class DesktopApp(QMainWindow):
    def __init__(self, session_manager: SessionManager) -> None:
        super().__init__()
        self._session_manager: SessionManager = session_manager
        self.setWindowTitle("SJTUClaw Desktop")
        self.setMinimumSize(1024, 640)
        self.resize(1200, 800)

        self._webview: QWebEngineView = QWebEngineView()
        # QWebEngineView's default backing surface is white.  When Chromium
        # repaints a focused textarea that surface can briefly show through a
        # dark/coloured page on Windows.  Give both QWidget and Chromium an
        # opaque theme-neutral backing colour before the first navigation.
        background = desktopBackgroundColor()
        self._webview.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        palette = self._webview.palette()
        palette.setColor(QPalette.ColorRole.Base, background)
        palette.setColor(QPalette.ColorRole.Window, background)
        self._webview.setPalette(palette)
        self._webview.page().setBackgroundColor(background)
        # Enable IME (needed for Chinese/Japanese/Korean input via Fcitx5/IBus).
        # WA_InputMethodEnabled + StrongFocus: Qt only forwards input-method
        # (composition) events to widgets that accept focus strongly.
        self._webview.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self._webview.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._webview.setUrl(QUrl(f"http://{HOST}:{PORT}/?entry=webgui"))
        # Passive SJTU credential capture (Settings->认证): the embedded
        # browser performs the login; this listener snapshots session cookies
        # into config/sjtu.json on completion. No bridge, no Playwright - the
        # SJTU integration is optional and must never block desktop startup.
        try:
            from app.webgui.SJTUAuthCapture import SJTUAuthCapture
            SJTUAuthCapture(self._webview, QUrl(f"http://{HOST}:{PORT}/?entry=webgui"))
        except Exception:
            pass

        layout: QVBoxLayout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._webview)

        container: QWidget = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._session_manager.saveAll()
        event.accept()


def main() -> None:
    qt_app: QApplication = QApplication(sys.argv)

    # 1. Port occupancy check - refuse to stomp on a running WebServer.
    if isPortInUse(HOST, PORT):
        QMessageBox.warning(
            None,
            "SJTUClaw Desktop",
            f"端口 {PORT} 已被占用。\n可能已有 WebServer 在运行，请先关闭占用该端口的进程后重试。",
        )
        sys.exit(1)

    # 2. Build the shared Runtime. Config/init errors surface as a dialog
    #    instead of a raw traceback.
    from app.runtime import buildRuntime, getSessionManager
    try:
        buildRuntime()
    except Exception as exc:
        QMessageBox.critical(
            None,
            "SJTUClaw Desktop 启动失败",
            f"初始化 Runtime 失败：\n{exc}",
        )
        sys.exit(1)

    session_manager: SessionManager = getSessionManager()

    # 3. Start the WebServer in a background daemon thread.
    server_thread: threading.Thread = threading.Thread(
        target=serveWebServer,
        args=(session_manager,),
        daemon=True,
    )
    server_thread.start()

    # 4. Wait until the server is accepting connections before loading the page.
    if not waitForServer(HOST, PORT, timeout=10.0):
        QMessageBox.warning(
            None,
            "SJTUClaw Desktop",
            f"WebServer 未能在端口 {PORT} 上启动，请检查日志后重试。",
        )
        sys.exit(1)

    # 5. Show the WebGUI.
    window: DesktopApp = DesktopApp(session_manager)
    window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()
