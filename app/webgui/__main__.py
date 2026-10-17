"""SJTUClaw Desktop - a thin launcher around the WebServer.

Starts the shared WebServer (app.webserver) on localhost:8000 and embeds
the WebGUI in a PyQt6 QWebEngineView. Before starting, it checks whether
port 8000 is already in use; if so, it warns the user via a Qt dialog and
exits (so two desktop instances never fight over the same port).

The desktop app reuses the same shared Runtime (PydanticAI runner,
ConversationService, tools, skills, scheduler, ...) as the WebServer - it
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
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PyQt6.QtCore import Qt, QUrl, QUrlQuery, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor, QPalette
from collections.abc import Callable

from app.webgui.SJTUAuthCapture import AUTH_COMPLETE_MARKER
from app.desktop.Config import DesktopConfig, loadDesktopConfig, saveDesktopConfig
from app.desktop.Text import t
from app.desktop.Icons import applicationIcon
from app.desktop.tray.Tray import Tray
from app.desktop.tray.TrayBackend import TrayEntry, TrayItem, TraySeparator

from agent.conversations.ConversationService import ConversationService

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


def serveWebServer(session_manager: ConversationService) -> None:
    """Build the shared WebServer app and run uvicorn (blocking; call in a thread)."""
    from app.webserver.Server import createWebServerApp
    app = createWebServerApp(session_manager, dev=False)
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
        self.setWindowTitle(t("login.title", site=site))
        self.resize(960, 680)

        from PyQt6.QtWebEngineCore import QWebEnginePage
        self._webview: QWebEngineView = QWebEngineView()
        self._webview.setPage(QWebEnginePage(profile, self._webview))

        hint = QLabel(t("login.hint"))
        hint.setWordWrap(True)

        finish = QPushButton(t("login.finish"))
        finish.clicked.connect(self._finishClicked)
        cancel = QPushButton(t("common.cancel"))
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
    #: Emitted when the persisted locale changes; rebuilds the native tray menu.
    localeChanged = pyqtSignal()

    def __init__(self, session_manager: ConversationService, config: DesktopConfig) -> None:
        super().__init__()
        self._session_manager: ConversationService = session_manager
        self._config: DesktopConfig = config
        self._tray: Tray | None = None
        self._quitting = False
        self.setWindowTitle("SJTUClaw Desktop")
        self.setWindowIcon(applicationIcon())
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
        settings = self._webview.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PdfViewerEnabled, True)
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
        try:
            from app.runtime import setLocaleListener
            setLocaleListener(self.localeChanged.emit)
        except Exception:
            pass
        self.localeChanged.connect(self._onLocaleChanged)
        self._installTray()

    @property
    def trayAvailable(self) -> bool:
        return self._tray is not None and self._tray.available

    # ── Tray ───────────────────────────────────────────────────────
    def _installTray(self) -> None:
        self._tray = Tray(
            icon=applicationIcon(),
            tooltip=t("tray.tooltipDesktop"),
            menu=self._trayMenu(),
            on_activate=self.toggleFromTray,
        )

    def _trayMenu(self) -> list[TrayEntry]:
        return [
            TrayItem(
                t("tray.hideWindow") if self.isVisible() else t("tray.showWindow"),
                self.toggleFromTray,
            ),
            TrayItem(
                t("tray.closeToTray"),
                self._toggleCloseToTray,
                checkable=True,
                checked=self._config.close_to_tray,
            ),
            TraySeparator(),
            TrayItem(t("tray.quit"), self.quit),
        ]

    def _onLocaleChanged(self) -> None:
        """Re-render the tray in the newly persisted language."""
        if self._tray is None:
            return
        self._tray.updateMenu(self._trayMenu())
        self._tray.updateTooltip(t("tray.tooltipDesktop"))

    def _toggleCloseToTray(self) -> None:
        self._config = saveDesktopConfig(close_to_tray=not self._config.close_to_tray)
        QApplication.setQuitOnLastWindowClosed(not self._config.close_to_tray)
        self._refreshTrayMenu()

    def _refreshTrayMenu(self) -> None:
        if self._tray is not None:
            self._tray.updateMenu(self._trayMenu())

    def toggleFromTray(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self._hideToTray()
        else:
            self.showFromTray()

    def showFromTray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._refreshTrayMenu()

    def _hideToTray(self) -> None:
        # The login dialog is parented to this window, so hiding it would
        # hide an in-progress sign-in too and strand the user.
        if self._login_dialog is not None:
            if self._tray is not None:
                self._tray.notify(t("tray.loginPendingTitle"), t("tray.loginPendingBody"))
            return
        self.hide()
        self._refreshTrayMenu()

    def quit(self) -> None:
        self._quitting = True
        if self._tray is not None:
            self._tray.shutdown()
        QApplication.instance().quit()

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
        # Without a usable tray, hiding the only window would make the app
        # unreachable, so close-to-tray applies only when the icon exists.
        if self._config.close_to_tray and not self._quitting and self.trayAvailable:
            event.ignore()
            self._hideToTray()
            return
        event.accept()


def main() -> None:
    qt_app: QApplication = QApplication(sys.argv)
    # Name the app so QtWebEngine storage lands in ~/.local/share/SJTUClaw
    # instead of a path derived from the script filename.
    qt_app.setApplicationName("SJTUClaw")
    desktop_config = loadDesktopConfig()
    # Closing the window hides it instead, so Qt must not treat the last
    # window going away as the end of the process.
    qt_app.setQuitOnLastWindowClosed(not desktop_config.close_to_tray)

    # 1. Port occupancy check - refuse to stomp on a running WebServer.
    if isPortInUse(HOST, PORT):
        QMessageBox.warning(
            None,
            t("desktop.portInUseTitle"),
            t("desktop.portInUseBody", port=PORT),
        )
        sys.exit(1)

    # 2. Build the shared Runtime. Config/init errors surface as a dialog
    #    instead of a raw traceback.
    from app.runtime import buildRuntime, getSessionService
    try:
        buildRuntime()
    except Exception as exc:
        QMessageBox.critical(
            None,
            t("desktop.runtimeFailedTitle"),
            t("desktop.runtimeFailedBody", error=exc),
        )
        sys.exit(1)

    session_manager: ConversationService = getSessionService()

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
            t("desktop.portInUseTitle"),
            t("desktop.serverFailedBody", port=PORT),
        )
        sys.exit(1)

    # 5. Show the WebGUI.
    window: DesktopApp = DesktopApp(session_manager, desktop_config)
    if not (desktop_config.start_hidden and window.trayAvailable):
        window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()
