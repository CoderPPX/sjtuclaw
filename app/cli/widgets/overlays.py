"""Overlay modal screens: command palette, help, approval."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, ListView, ListItem, Static


class OverlayScreen(ModalScreen):
    """Base for modal overlays."""

    DEFAULT_CSS = """
    OverlayScreen { align: center middle; }
    .overlay-box {
        width: 70; max-height: 70%;
        border: solid $accent; background: $surface;
        padding: 1 2;
    }
    .overlay-title { text-style: bold; color: $accent; padding: 0 0 1 0; border-bottom: solid $border; }
    """

    def dismissWith(self, result: object) -> None:
        self.dismiss(result)


class CommandPaletteOverlay(OverlayScreen):
    """Ctrl+P: full command palette with search box."""

    def __init__(self, commands: list, engine) -> None:
        super().__init__()
        self._commands = commands
        self._engine = engine
        self._matches: list = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="overlay-box"):
            yield Static("Command Palette", classes="overlay-title")
            yield Input(placeholder="Search commands…", id="overlay-search")
            yield ListView(id="overlay-cmd-list")
        yield Static("", id="overlay-desc")

    def on_mount(self) -> None:
        self._update("")
        self.query_one("#overlay-search", Input).focus()

    def _update(self, query: str) -> None:
        self._matches = self._engine.fuzzyMatch(query)
        lv = self.query_one("#overlay-cmd-list", ListView)
        lv.clear()
        for c in self._matches:
            lv.append(ListItem(Static(f"/{c.name}  —  {c.description}")))
        if self._matches:
            desc = f"{self._matches[0].usage}\n{self._matches[0].description}"
        else:
            desc = "No matches"
        self.query_one("#overlay-desc", Static).update(desc)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "overlay-search":
            self._update(event.value)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        idx = event.list_view.index
        if idx is not None and idx < len(self._matches):
            self.dismissWith(self._matches[idx].name)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "overlay-search":
            if self._matches:
                self.dismissWith(self._matches[0].name)
            else:
                self.dismissWith(None)

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.dismissWith(None)


class HelpDialog(OverlayScreen):
    """F1: shortcuts + slash commands."""

    def __init__(self, commands: list) -> None:
        super().__init__()
        self._commands = commands

    def compose(self) -> ComposeResult:
        with Vertical(classes="overlay-box"):
            yield Static("Help", classes="overlay-title")
            yield Static(
                "[bold]Shortcuts[/bold]\n"
                "  Ctrl+N  New Session\n"
                "  Ctrl+P  Command Palette\n"
                "  Ctrl+L  Clear Conversation\n"
                "  Ctrl+R  Regenerate (n/a)\n"
                "  F1      Help\n"
                "  Ctrl+C  Quit\n"
                "  ↑/↓     History / Palette nav\n"
                "  Tab     Autocomplete\n"
                "  Esc     Close palette",
                id="overlay-help",
            )
            yield Static("")
            yield Static("[bold]Slash Commands[/bold]")
            lines = []
            for c in self._commands:
                lines.append(f"  [cyan]/{c.name}[/cyan]  —  {c.description}")
            yield Static("\n".join(lines), id="overlay-cmds")

    def on_key(self, event) -> None:
        if event.key in ("escape", "enter"):
            self.dismissWith(None)


class ApprovalDialog(OverlayScreen):
    """Approval request dialog with Approve / Reject."""

    def __init__(self, approval) -> None:
        super().__init__()
        self._approval = approval

    def compose(self) -> ComposeResult:
        with Vertical(classes="overlay-box"):
            yield Static("Approval Required", classes="overlay-title")
            yield Static(f"Tool: {self._approval.tool_name}")
            yield Static(f"Args: {self._approval.arguments}")
            yield Static(f"ID:   {self._approval.approval_id[:8]}")
            with Vertical(classes="approval-buttons"):
                yield Button("Approve [y]", id="btn-approve", variant="success")
                yield Button("Reject [n]", id="btn-reject", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-approve":
            self.dismissWith("approve")
        else:
            self.dismissWith("reject")

    def on_key(self, event) -> None:
        if event.key == "y":
            self.dismissWith("approve")
        elif event.key in ("n", "escape"):
            self.dismissWith("reject")
