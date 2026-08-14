"""TJUclaw Desktop - a thin launcher around the WebServer.

Starts the shared WebServer (app.webserver) on localhost:8000 and embeds
the WebGUI in a PyQt6 QWebEngineView. Before starting, it checks whether
port 8000 is already in use; if so, it warns the user via a Qt dialog and
exits (so two desktop instances never fight over the same port).

The desktop app reuses the same shared Runtime (AgentRuntime,
SessionManager, tools, skills, scheduler, ...) as the WebServer - it
implements no business logic of its own.
"""

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn


def _bundleRoot() -> str:
    """Return the portable app folder both in source and PyInstaller builds."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return _PROJECT_ROOT

# Allow `python app/webgui/__main__.py` (script mode) to resolve the
# `app` / `agent` packages the same way `python -m app.webgui` would.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# All relative config/data paths deliberately resolve next to TJUclaw.exe.
# This keeps API keys, Canvas tokens and user data outside the executable and
# makes the release safe to move or delete as a single folder.
os.chdir(_bundleRoot())


def _migrateLegacyPortableRuntimeConfig() -> None:
    """Remove the Linux-only shell shipped by early Windows portable builds.

    TJUclaw v0.1.0 mistakenly generated ``config/runtime.json`` with
    ``"shell": "bash"``. That is a default rather than a user choice, and
    prevents Windows machines without Git Bash from starting. Keep explicit
    user shell choices untouched; only remove this known legacy default in a
    frozen Windows release so normal shell auto-discovery can select PowerShell
    or cmd instead.
    """
    if not (getattr(sys, "frozen", False) and os.name == "nt"):
        return
    path = Path("config/runtime.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("shell") != "bash":
            return
        data.pop("shell")
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except (OSError, json.JSONDecodeError):
        # RuntimeConfig reports a detailed error for damaged config files.
        return


_migrateLegacyPortableRuntimeConfig()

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

from agent.runtime.AgentRuntime import AgentRuntime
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


def writeStartupDiagnostic(message: str) -> None:
    """Persist a non-secret startup error next to the portable executable."""
    try:
        Path("tjuclaw-startup.log").write_text(message + "\n", encoding="utf-8")
    except OSError:
        pass


def reportStartupDiagnostic(message: str) -> None:
    """Write startup diagnostics even in a windowed executable without stderr."""
    try:
        if sys.stderr is not None:
            print(message, file=sys.stderr, flush=True)
    except OSError:
        pass
    writeStartupDiagnostic(message)


def serveWebServer(agent_runtime: AgentRuntime, session_manager: SessionManager) -> None:
    """Build the shared WebServer app and run uvicorn (blocking; call in a thread)."""
    try:
        from app.webserver.Server import createWebServerApp
        app = createWebServerApp(session_manager, agent_runtime, dev=False)
        # A frozen ``--windowed`` executable has no stdout/stderr handles.
        # Uvicorn's default logging and lifespan supervisor can then stop its
        # background thread before it binds a port. The WebGUI has no ASGI
        # lifespan hooks, so use a quiet, direct server instance instead.
        config = uvicorn.Config(
            app,
            host=HOST,
            port=PORT,
            lifespan="off",
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.run()
        if not server.started:
            writeStartupDiagnostic(f"WebServer exited before listening on {HOST}:{PORT}.")
    except BaseException as exc:
        diagnostic = f"WebServer startup failed: {exc}"
        reportStartupDiagnostic(diagnostic)


class DesktopApp(QMainWindow):
    def __init__(self, session_manager: SessionManager) -> None:
        super().__init__()
        self._session_manager: SessionManager = session_manager
        self.setWindowTitle("TJUclaw Desktop")
        self.resize(1200, 800)

        self._webview: QWebEngineView = QWebEngineView()
        # Chromium's default backing surface is white. On Windows it can show
        # through a dark page during a focused-input repaint or model reload.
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
            "TJUclaw Desktop",
            f"端口 {PORT} 已被占用。\n可能已有 WebServer 在运行，请先关闭占用该端口的进程后重试。",
        )
        sys.exit(1)

    # 2. Build the shared Runtime. Config/init errors surface as a dialog
    #    instead of a raw traceback.
    from app.runtime import buildRuntime, getRuntime, getSessionManager
    try:
        buildRuntime()
    except Exception as exc:
        diagnostic = f"Runtime initialization failed: {exc}"
        reportStartupDiagnostic(diagnostic)
        QMessageBox.critical(
            None,
            "TJUclaw Desktop 启动失败",
            f"初始化 Runtime 失败：\n{exc}",
        )
        sys.exit(1)

    agent_runtime: AgentRuntime = getRuntime()
    session_manager: SessionManager = getSessionManager()

    # 3. Start the WebServer in a background daemon thread.
    server_thread: threading.Thread = threading.Thread(
        target=serveWebServer,
        args=(agent_runtime, session_manager),
        daemon=True,
    )
    server_thread.start()

    # 4. Wait until the server is accepting connections before loading the page.
    if not waitForServer(HOST, PORT, timeout=10.0):
        diagnostic = f"WebServer did not start on {HOST}:{PORT}."
        reportStartupDiagnostic(diagnostic)
        QMessageBox.warning(
            None,
            "TJUclaw Desktop",
            f"WebServer 未能在端口 {PORT} 上启动，请检查日志后重试。",
        )
        sys.exit(1)

    # 5. Show the WebGUI.
    window: DesktopApp = DesktopApp(session_manager)
    window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()
