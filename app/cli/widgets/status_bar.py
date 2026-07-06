"""Status indicator bar."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import Static


class StatusBar(Static):
    """Left side status indicator."""

    def compose(self) -> ComposeResult:
        yield Static("● Idle", id="status-indicator", classes="status-idle")

    def setStatus(self, status: str) -> None:
        colors = {
            "idle": "status-idle",
            "thinking": "status-thinking",
            "streaming": "status-streaming",
            "error": "status-error",
        }
        si = self.query_one("#status-indicator", Static)
        cls = colors.get(status.lower(), "status-idle")
        si.remove_class("status-idle status-thinking status-streaming status-error")
        si.add_class(cls)
        si.update(f"● {status}")
