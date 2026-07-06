"""SJTUClaw Textual CLI Application."""

from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.reactive import reactive

from app.cli.screens.main import MainScreen
from app.cli.runtime import buildRuntime, getSessionManager


class SJTUClawApp(App):
    """Main Textual CLI application."""

    CSS_PATH = "css/main.tcss"
    TITLE = "SJTUClaw"
    SUB_TITLE = ""

    BINDINGS = [
        Binding("ctrl+n", "new_session", "New Session"),
        Binding("ctrl+l", "clear_conversation", "Clear"),
        Binding("ctrl+c", "quit", "Quit"),
        Binding("f1", "show_help", "Help"),
        Binding("ctrl+r", "regenerate", "Regen"),
    ]

    SCREENS = {"main": MainScreen}
    DEFAULT_SCREEN = "main"

    status: reactive[str] = reactive("Idle")

    def __init__(self) -> None:
        super().__init__()
        buildRuntime()

    def on_mount(self) -> None:
        self.push_screen("main")

    def action_new_session(self) -> None:
        getSessionManager().new()
        self.refresh()

    def action_clear_conversation(self) -> None:
        session = getSessionManager().current()
        if session:
            session.conversation.clear()
        self.refresh()

    def action_show_help(self) -> None:
        self.notify(
            "Ctrl+N: New Session\nCtrl+L: Clear\nCtrl+R: Regenerate\nF1: Help\nCtrl+C: Quit",
            title="Help",
            timeout=10,
        )

    def action_regenerate(self) -> None:
        pass  # Not yet supported by runtime

    def watch_status(self, value: str) -> None:
        self.sub_title = value


def main() -> None:
    app = SJTUClawApp()
    app.run()


if __name__ == "__main__":
    main()
