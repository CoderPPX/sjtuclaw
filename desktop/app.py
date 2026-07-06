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
from PyQt6.QtCore import QUrl, Qt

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


def buildAgentRuntime() -> AgentRuntime:
    """Build the AgentRuntime with all its dependencies."""
    config = loadModel()
    client = LLMClient(config)
    runtime_config = RuntimeConfig()
    context_builder = ContextBuilder(runtime_config)
    token_estimator = TokenEstimator()
    summarizer = Summarizer(client)
    compaction_manager = CompactionManager(summarizer, token_estimator, runtime_config)
    tool_registry = ToolRegistry()
    tool_executor = ToolExecutor(tool_registry)
    session_manager = SessionManager()

    # Register built-in tools
    from main import EchoTool
    tool_registry.register(EchoTool())

    agent_runtime = AgentRuntime(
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
        self._session_manager = session_manager
        self.setWindowTitle("SJTUClaw Desktop")
        self.resize(1200, 800)

        self._webview = QWebEngineView()

        # The React frontend loads from a local file and connects to Gateway via HTTP
        # We need to serve the frontend via the Gateway to avoid CORS issues when
        # loading from file:// URLs.
        url = f"http://{GATEWAY_HOST}:{GATEWAY_PORT}/ui"
        self._webview.setUrl(QUrl(url))

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._webview)

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

    def closeEvent(self, event) -> None:
        self._session_manager.saveAll()
        event.accept()


def serveGateway(
    agent_runtime: AgentRuntime,
    session_manager: SessionManager,
) -> None:
    """Run the Gateway in a background thread."""
    attachment_store = AttachmentStore()
    attachment_index = AttachmentIndex(attachment_store)
    app = createGatewayApp(session_manager, agent_runtime, attachment_store, attachment_index)

    # Serve the frontend static file
    from fastapi.responses import FileResponse

    @app.get("/ui")
    async def ui():
        return FileResponse(str(FRONTEND_PATH), media_type="text/html")

    uvicorn.run(app, host=GATEWAY_HOST, port=GATEWAY_PORT, log_level="warning")


def main() -> None:
    agent_runtime, session_manager = buildAgentRuntime()

    # Start Gateway in background thread
    gw_thread = threading.Thread(
        target=serveGateway,
        args=(agent_runtime, session_manager),
        daemon=True,
    )
    gw_thread.start()

    # Start PyQt6 GUI
    qt_app = QApplication(sys.argv)
    window = DesktopApp(session_manager)
    window.show()
    sys.exit(qt_app.exec())


if __name__ == "__main__":
    main()
