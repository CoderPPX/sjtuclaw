"""SJTUClaw Textual CLI Application."""

from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.reactive import reactive

from app.cli.screens.main import MainScreen
from app.cli.runtime import buildRuntime, getSessionManager, getModelName


class SJTUClawApp(App):
    """Main Textual CLI application."""

    CSS_PATH = "css/main.tcss"
    TITLE = "SJTUClaw"

    BINDINGS = [
        Binding("ctrl+n", "new_session", "New Session", show=True),
        Binding("ctrl+l", "clear_conversation", "Clear", show=True),
        Binding("ctrl+r", "regenerate", "Regen", show=True),
        Binding("f1", "show_help", "Help", show=True),
        Binding("ctrl+c", "quit", "Quit", show=True),
    ]

    SCREENS = {"main": MainScreen}

    status: reactive[str] = reactive("Idle")

    def __init__(self) -> None:
        super().__init__()
        buildRuntime()

    def on_mount(self) -> None:
        self.push_screen("main")
        self.set_interval(1.0, self._refreshHeader)

    def _refreshHeader(self) -> None:
        sm = getSessionManager()
        cur = sm.current()
        session_name = cur.title if cur else "none"
        self.sub_title = f"{getModelName()}  |  Session: {session_name}  |  {self.status}"

    def watch_status(self, value: str) -> None:
        self._refreshHeader()

    # ── Status helper (called by widgets via app.status) ───────────────
    def setStatus(self, status: str) -> None:
        self.status = status
        try:
            self.screen.query_one("StatusBar").setStatus(status)
        except Exception:
            pass

    # ── Actions ─────────────────────────────────────────────────────────
    def action_new_session(self) -> None:
        sm = getSessionManager()
        sm.new()
        self._refreshSidebar()
        self._refreshConversation()

    def action_clear_conversation(self) -> None:
        session = getSessionManager().current()
        if session:
            session.conversation.clear()
        self._refreshConversation()

    def action_show_help(self) -> None:
        from app.cli.command_registry import loadRuntimeCommands
        lines = ["[bold]Commands:[/bold]"]
        for c in loadRuntimeCommands():
            lines.append(f"  [cyan]/{c.name}[/cyan]  —  {c.description}")
        lines.append("")
        lines.append("[bold]Keys:[/bold]  Ctrl+N New  Ctrl+L Clear  Ctrl+R Regen  F1 Help  Ctrl+C Quit")
        self.notify("\n".join(lines), title="Help", timeout=15)

    def action_regenerate(self) -> None:
        self.notify("Regenerate not supported by runtime yet", severity="warning")

    # ── Refresh helpers (call after runtime state changes) ─────────────
    def _refreshSidebar(self) -> None:
        try:
            self.screen.query_one("CliSidebar").refreshAll()
        except Exception:
            pass

    def _refreshConversation(self) -> None:
        try:
            self.screen.query_one("ConversationView").refreshMessages()
        except Exception:
            pass


def main() -> None:
    app = SJTUClawApp()
    app.run()


if __name__ == "__main__":
    main()
