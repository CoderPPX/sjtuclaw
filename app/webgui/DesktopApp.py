"""SJTUClaw Desktop — PyQt6 + QWebEngineView + React frontend.

Launches the Gateway server in a background thread and embeds the
React frontend in a QWebEngineView.
"""

import os
import sys
import threading
import uvicorn
from pathlib import Path

# ── IME bootstrap (must run BEFORE QApplication is created) ──────────
# The pip PyQt6-Qt6 wheel bundles Qt 6.11.x whose platforminputcontexts
# dir ships only libcompose + libibus — NO fcitx plugin. The system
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

from PyQt6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QCloseEvent
from fastapi.responses import FileResponse

from agent.providers.ModelLoader import loadModel
from agent.providers.LLMClient import LLMClient
from agent.sessions.SessionManager import SessionManager
from agent.context.ContextBuilder import ContextBuilder
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.context.Summarizer import Summarizer
from agent.context.CompactionManager import CompactionManager
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.ToolExecutor import ToolExecutor
from agent.runtime.AgentRuntime import AgentRuntime
from gateway.GatewayServer import createGatewayApp
from gateway.AttachmentStore import AttachmentStore, AttachmentIndex


GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 8765
FRONTEND_PATH = Path(__file__).parent / "index.html"


def buildAgentRuntime() -> tuple[AgentRuntime, SessionManager]:
    """Build the AgentRuntime via the shared runtime bridge (app.runtime).

    The desktop app reuses the same singletons as the webserver so tools,
    approval manager, download registry, scheduler, etc. are shared.
    """
    from app.runtime import buildRuntime, getRuntime, getSessionManager
    buildRuntime()
    return getRuntime(), getSessionManager()


class DesktopApp(QMainWindow):
    def __init__(self, session_manager: SessionManager) -> None:
        super().__init__()
        self._session_manager: SessionManager = session_manager
        self.setWindowTitle("SJTUClaw Desktop")
        self.resize(1200, 800)

        self._webview: QWebEngineView = QWebEngineView()
        # Enable IME (needed for Chinese/Japanese/Korean input via Fcitx5/IBus).
        # WA_InputMethodEnabled + StrongFocus: Qt only forwards input-method
        # (composition) events to widgets that accept focus strongly.
        self._webview.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self._webview.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        url = f"http://{GATEWAY_HOST}:{GATEWAY_PORT}/ui"
        self._webview.setUrl(QUrl(url))

        layout: QVBoxLayout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._webview)

        container: QWidget = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._session_manager.saveAll()
        event.accept()


def serveGateway(
    agent_runtime: AgentRuntime,
    session_manager: SessionManager,
) -> None:
    """Run the Gateway in a background thread."""
    from app.runtime import (
        getApprovalManager,
        getAttachmentIndex,
        getAttachmentStore,
        getCommandRegistry,
        getContextBuilder,
        getDownloadRegistry,
        getRuntimeConfig,
        getWorkspaceManager,
        reloadModels,
    )
    from agent.approval.ApprovalManager import ApprovalManager
    from gateway.DownloadRegistry import DownloadRegistry
    try:
        cb = getContextBuilder()
        rc = getRuntimeConfig()
        wm = getWorkspaceManager()
        attachment_store = getAttachmentStore()
        attachment_index = getAttachmentIndex()
        download_registry = getDownloadRegistry()
        approval_manager = getApprovalManager()
        command_registry = getCommandRegistry()
    except Exception:
        cb = rc = wm = None
        attachment_store = AttachmentStore()
        attachment_index = AttachmentIndex(attachment_store)
        download_registry = DownloadRegistry()
        approval_manager = ApprovalManager()
        command_registry = None
    app = createGatewayApp(
        session_manager, agent_runtime, attachment_store, attachment_index,
        context_builder=cb, runtime_config=rc, model_reloader=reloadModels,
        workspace_manager=wm,
        download_registry=download_registry, approval_manager=approval_manager,
        command_registry=command_registry,
    )

    @app.get("/ui")
    async def ui() -> FileResponse:
        return FileResponse(str(FRONTEND_PATH), media_type="text/html")

    uvicorn.run(app, host=GATEWAY_HOST, port=GATEWAY_PORT, log_level="warning")


def main() -> None:
    agent_runtime, session_manager = buildAgentRuntime()

    gw_thread: threading.Thread = threading.Thread(
        target=serveGateway,
        args=(agent_runtime, session_manager),
        daemon=True,
    )
    gw_thread.start()

    qt_app: QApplication = QApplication(sys.argv)
    window: DesktopApp = DesktopApp(session_manager)
    window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()
