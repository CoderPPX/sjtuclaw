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

from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PyQt6.QtCore import Qt, QUrl, QUrlQuery, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor, QPalette
from collections.abc import Callable

from app.webgui.SJTUAuthCapture import AUTH_COMPLETE_MARKER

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


class SJTULoginDialog(QDialog):
    """Embedded login window for one SJTU site (Settings->认证 -> Sign in).

    Hosts its own QWebEngineView on the SAME persistent profile as the main
    view: the login is first-party (cookies always hold, unlike the
    third-party iframe) and the main app UI is never navigated away. The
    shared profile means the existing cookie capture (cookieAdded -> probe ->
    save) works unchanged; ``on_captured`` fires on success so the shell can
    close the window and refresh the app page.
    """

    def __init__(
        self,
        site: str,
        login_url: str,
        profile: QWebEngineProfile,
        on_captured: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._site = site
        self._on_captured = on_captured
        self.setWindowTitle(f"登录 {site} - SJTUClaw")
        self.resize(960, 680)

        from PyQt6.QtWebEngineCore import QWebEnginePage
        self._webview: QWebEngineView = QWebEngineView()
        self._webview.setPage(QWebEnginePage(profile, self._webview))

        hint = QLabel(
            "在上方页面完成登录;登录成功后本窗口会自动关闭。\n"
            "遇到问题可直接点击「完成并关闭」,或关闭此窗口重试。"
        )
        hint.setWordWrap(True)

        finish = QPushButton("完成并关闭")
        finish.clicked.connect(self._finishClicked)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(finish)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._webview, 1)
        layout.addLayout(buttons)

        self._webview.setUrl(QUrl(login_url))

    def _finishClicked(self) -> None:
        try:
            self._on_captured(self._site)
        finally:
            self.accept()


class DesktopApp(QMainWindow):
    #: Emitted from any thread (the gateway runs in a worker thread); the
    #: connected slot runs on the Qt main thread and opens the login window.
    loginRequested = pyqtSignal(str)

    def __init__(self, session_manager: SessionManager) -> None:
        super().__init__()
        self._session_manager: SessionManager = session_manager
        self.setWindowTitle("SJTUClaw Desktop")
        self.setMinimumSize(1024, 640)
        self.resize(1200, 800)
        self._login_dialog: SJTULoginDialog | None = None

        self._webview: QWebEngineView = QWebEngineView()
        # Qt 6's default profile is off-the-record (pure in-memory): logins
        # would evaporate on restart. Attach a named persistent profile so
        # sessions survive and capture can replay stored cookies.
        self._profile: QWebEngineProfile = QWebEngineProfile("sjtuclaw", self)
        # SSO sessions live in session cookies (no expiry); the default
        # policy discards them on exit, which would force a re-login on
        # every restart. Force-persist them - server-side validity is still
        # checked by the capture probe and the gateway status probe.
        self._profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        self._webview.setPage(QWebEnginePage(self._profile, self._webview))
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
            # Hold a reference: PyQt signal connections to a plain Python
            # object do NOT keep it alive - once garbage-collected the
            # cookie/url listeners silently vanish.
            self._auth_capture = SJTUAuthCapture(
                self._webview, QUrl(f"http://{HOST}:{PORT}/?entry=webgui"))
            self._auth_capture.onSaved = self._onCaptureSaved
        except Exception:
            import sys
            print("[webgui] SJTUAuthCapture init failed; auth capture disabled",
                  file=sys.stderr)
            import traceback
            traceback.print_exc()

        layout: QVBoxLayout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._webview)

        container: QWidget = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

        # Escape hatch + capture trigger removed: with the dedicated login
        # window the main view is never navigated away, so no menubar is
        # needed. Register the window opener for the Settings->认证 begin
        # endpoint (called from the gateway worker thread; the signal marshals
        # to the Qt main thread).
        try:
            from app.runtime import setSjtuLoginOpener
            setSjtuLoginOpener(self.loginRequested.emit)
        except Exception:
            pass
        self.loginRequested.connect(self.openLoginDialog)

    def openLoginDialog(self, site: str) -> None:
        """Open the embedded login window for one site (Qt main thread)."""
        from agent.integrations.sjtu.CaptureRecipes import recipeForSite
        recipe = recipeForSite(site)
        if recipe is None or self._login_dialog is not None:
            return
        self._login_dialog = SJTULoginDialog(
            recipe.site, recipe.login_url, self._profile,
            on_captured=self._onCaptureSaved, parent=self)
        self._login_dialog.show()

    def _onCaptureSaved(self, site: str) -> None:
        """Session validated + saved: close the login window, refresh the app
        page via the auth=complete marker (toast + Settings reopen)."""
        if self._login_dialog is not None:
            self._login_dialog.deleteLater()
            self._login_dialog = None
        url = QUrl(f"http://{HOST}:{PORT}/?entry=webgui")
        query = QUrlQuery(url)
        query.addQueryItem("auth", AUTH_COMPLETE_MARKER)
        query.addQueryItem("site", site)
        url.setQuery(query)
        self._webview.setUrl(url)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._session_manager.saveAll()
        event.accept()


def main() -> None:
    qt_app: QApplication = QApplication(sys.argv)
    # Name the app so QtWebEngine storage lands in ~/.local/share/SJTUClaw
    # instead of a path derived from the script filename.
    qt_app.setApplicationName("SJTUClaw")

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
