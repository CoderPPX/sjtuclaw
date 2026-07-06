"""Status indicator bar."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import Static


class StatusBar(Static):
    """Status indicator showing Runtime state."""

    DEFAULT_CSS = """
    StatusBar { width: 18; min-width: 14; height: 3; padding: 1 1; text-style: bold; }
    """

    def compose(self) -> ComposeResult:
        yield Static("● Idle", id="status-indicator", classes="status-idle")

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
