"""Main screen with fixed layout per tui.md."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Footer

from app.cli.widgets.header import CliHeader
from app.cli.widgets.sidebar import CliSidebar
from app.cli.widgets.conversation import ConversationView
from app.cli.widgets.status_bar import StatusBar
from app.cli.widgets.input_bar import InputArea


class MainScreen(Screen):
    """Fixed layout: Header / Body[Sidebar + MainPanel] / Footer."""

    def compose(self) -> ComposeResult:
        yield CliHeader()
        with Horizontal(id="body"):
            yield CliSidebar()
            with Vertical(id="main-panel"):
                yield ConversationView()
                yield StatusBar()
                yield InputArea()
        yield Footer()
