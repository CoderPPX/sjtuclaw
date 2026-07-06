"""Main screen with fixed layout."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Footer, Header

from app.cli.widgets.sidebar import CliSidebar
from app.cli.widgets.conversation import ConversationView
from app.cli.widgets.input_bar import CliInput, CommandPalette
from app.cli.widgets.status_bar import StatusBar


class MainScreen(Screen):
    """Main screen with fixed layout: Header / Sidebar+Conversation / Status+Input / Footer."""

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id="main-region"):
            with Horizontal(id="middle"):
                yield CliSidebar()
                yield ConversationView()
            with Horizontal(id="input-bar"):
                yield StatusBar()
                yield CliInput()
                yield CommandPalette(id="cmd-palette")
        yield Footer()
