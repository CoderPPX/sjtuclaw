"""Status bar: Runtime Status | Current Tool | Token Streaming."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static


class StatusBar(Horizontal):
    """Single-line status bar in the main panel."""

    def compose(self) -> ComposeResult:
        yield Static("● Idle", id="status-indicator", classes="status-idle")
        yield Static("", id="current-tool")
        yield Static("", id="token-stream")

    def setStatus(self, status: str) -> None:
        si = self.query_one("#status-indicator", Static)
        classes = {
            "idle": "status-idle",
            "thinking": "status-thinking",
            "calling tool": "status-calling-tool",
            "waiting approval": "status-waiting-approval",
            "streaming": "status-streaming",
            "finished": "status-finished",
            "error": "status-error",
        }
        cls = classes.get(status.lower(), "status-idle")
        si.remove_classes(
            "status-idle status-thinking status-calling-tool "
            "status-waiting-approval status-streaming status-finished status-error"
        )
        si.add_class(cls)
        si.update(f"● {status}")

    def setCurrentTool(self, tool_name: str) -> None:
        self.query_one("#current-tool", Static).update(
            f"🔧 {tool_name}" if tool_name else ""
        )

    def setTokenStream(self, info: str) -> None:
        self.query_one("#token-stream", Static).update(info)
