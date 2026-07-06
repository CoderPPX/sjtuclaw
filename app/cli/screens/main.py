"""Main screen with fixed layout."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Footer, Static

from app.cli.widgets.header import CliHeader
from app.cli.widgets.sidebar import CliSidebar
from app.cli.widgets.conversation import ConversationView
from app.cli.widgets.input_bar import CliInput
from app.cli.widgets.status_bar import StatusBar


class MainContent(Horizontal):
    """Horizontal split: sidebar + conversation."""

    def compose(self) -> ComposeResult:
        yield CliSidebar()
        yield ConversationView()


class BottomBar(Horizontal):
    """Status + Input row."""

    def compose(self) -> ComposeResult:
        yield StatusBar()
        yield CliInput()


class MainScreen(Screen):
    """Main screen with fixed layout."""

    def compose(self) -> ComposeResult:
        yield CliHeader()
        yield MainContent()
        yield BottomBar()
        yield Footer()
