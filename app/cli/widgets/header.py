"""Single-line header: Title | Provider | Model | Session | Status."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static

from app.cli.runtime import getModelName, getSessionManager


class CliHeader(Horizontal):
    """Compact single-line header showing runtime info."""

    DEFAULT_CSS = ""  # styled via main.tcss

    def compose(self) -> ComposeResult:
        yield Static("SJTUClaw", id="hdr-title")
        yield Static("│", classes="hdr-sep")
        yield Static("", id="hdr-provider")
        yield Static("│", classes="hdr-sep")
        yield Static("", id="hdr-model")
        yield Static("│", classes="hdr-sep")
        yield Static("", id="hdr-session")
        yield Static("", id="hdr-status", classes="hdr-status hdr-status-idle")

    def on_mount(self) -> None:
        self._refresh()
        self.set_interval(1.0, self._refresh)

    def _refresh(self) -> None:
        model = getModelName()
        provider, _, model_name = model.partition(":")
        sm = getSessionManager()
        cur = sm.current()
        session_name = cur.title if cur else "none"
        try:
            self.query_one("#hdr-provider", Static).update(provider or "?")
            self.query_one("#hdr-model", Static).update(model_name or "?")
            self.query_one("#hdr-session", Static).update(f"Session: {session_name}")
        except Exception:
            pass

    def setStatus(self, status: str) -> None:
        try:
            st = self.query_one("#hdr-status", Static)
            classes = {
                "idle": "hdr-status-idle",
                "thinking": "hdr-status-thinking",
                "calling tool": "hdr-status-thinking",
                "waiting approval": "hdr-status-error",
                "streaming": "hdr-status-streaming",
                "finished": "hdr-status-idle",
                "error": "hdr-status-error",
            }
            cls = classes.get(status.lower(), "hdr-status-idle")
            st.remove_classes(
                "hdr-status-idle hdr-status-thinking hdr-status-streaming hdr-status-error"
            )
            st.add_class(cls)
            st.update(status)
        except Exception:
            pass
