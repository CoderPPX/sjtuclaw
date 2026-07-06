"""SJTUClaw Desktop — PyQt6 + QWebEngineView + React frontend.

Launches the Gateway server in a background thread and embeds the
React frontend in a QWebEngineView.
"""

import sys
import threading
import uvicorn
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QCloseEvent
from fastapi.responses import FileResponse

from agent.providers.model_loader import loadModel
from agent.providers.llm_client import LLMClient
from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder
from agent.context.runtime_config import RuntimeConfig
from agent.context.token_estimator import TokenEstimator
from agent.context.summarizer import Summarizer
from agent.context.compaction_manager import CompactionManager
from agent.tools.tool_registry import ToolRegistry
from agent.tools.tool_executor import ToolExecutor
from agent.runtime.agent_runtime import AgentRuntime
from gateway.gateway_server import createGatewayApp
from gateway.attachment_store import AttachmentStore, AttachmentIndex


GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 8765
FRONTEND_PATH = Path(__file__).parent.parent / "frontend" / "index.html"


def buildAgentRuntime() -> tuple[AgentRuntime, SessionManager]:
    """Build the AgentRuntime with all its dependencies."""
    config = loadModel()
    client: LLMClient = LLMClient(config)
    runtime_config: RuntimeConfig = RuntimeConfig()
    context_builder: ContextBuilder = ContextBuilder(runtime_config)
    token_estimator: TokenEstimator = TokenEstimator()
    summarizer: Summarizer = Summarizer(client)
    compaction_manager: CompactionManager = CompactionManager(summarizer, token_estimator, runtime_config)
    tool_registry: ToolRegistry = ToolRegistry()
    tool_executor: ToolExecutor = ToolExecutor(tool_registry)
    session_manager: SessionManager = SessionManager()

    # Register built-in tools
    from main import EchoTool
    tool_registry.register(EchoTool())

    agent_runtime: AgentRuntime = AgentRuntime(
        session_manager=session_manager,
        llm_client=client,
        context_builder=context_builder,
        compaction_manager=compaction_manager,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
        runtime_config=runtime_config,
    )
    return agent_runtime, session_manager


class DesktopApp(QMainWindow):
    def __init__(self, session_manager: SessionManager) -> None:
        super().__init__()
        self._session_manager: SessionManager = session_manager
        self.setWindowTitle("SJTUClaw Desktop")
        self.resize(1200, 800)

        self._webview: QWebEngineView = QWebEngineView()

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
    attachment_store: AttachmentStore = AttachmentStore()
    attachment_index: AttachmentIndex = AttachmentIndex(attachment_store)
    app = createGatewayApp(session_manager, agent_runtime, attachment_store, attachment_index)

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
