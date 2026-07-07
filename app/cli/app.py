"""SJTUClaw Textual CLI Application."""

from __future__ import annotations

from textual.app import App
from textual.binding import Binding
from textual.reactive import reactive

from app.cli.command_registry import loadRuntimeCommands
from app.cli.screens.main import MainScreen
from app.cli.runtime import (
    buildRuntime, getApprovalManager, getModelName, getSessionManager,
)
from app.cli.widgets.header import CliHeader
from app.cli.widgets.overlays import (
    ApprovalDialog, CommandPaletteOverlay, HelpDialog,
)
from app.cli.command_registry import CompletionEngine


class SJTUClawApp(App):
    """Main Textual CLI application."""

    CSS_PATH = "css/main.tcss"
    TITLE = "SJTUClaw"

    BINDINGS = [
        Binding("ctrl+n", "new_session", "New Session", show=True),
        Binding("ctrl+p", "command_palette", "Command", show=True),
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

    # ── Status ──────────────────────────────────────────────────────────
    def setStatus(self, status: str) -> None:
        self.status = status
        try:
            self.screen.query_one("StatusBar").setStatus(status)
        except Exception:
            pass
        try:
            self.screen.query_one(CliHeader).setStatus(status)
        except Exception:
            pass

    def setCurrentTool(self, tool_name: str) -> None:
        try:
            self.screen.query_one("StatusBar").setCurrentTool(tool_name)
        except Exception:
            pass

    # ── Actions ─────────────────────────────────────────────────────────
    def action_new_session(self) -> None:
        getSessionManager().new()
        self._refreshSidebar()
        self._refreshConversation()

    def action_clear_conversation(self) -> None:
        session = getSessionManager().current()
        if session:
            session.conversation.clear()
        self._refreshConversation()

    def action_show_help(self) -> None:
        self.push_screen(HelpDialog(loadRuntimeCommands()))

    def action_command_palette(self) -> None:
        cmds = loadRuntimeCommands()
        engine = CompletionEngine(cmds)
        self.push_screen(CommandPaletteOverlay(cmds, engine), self._onPaletteSelect)

    def _onPaletteSelect(self, name: object) -> None:
        if not name:
            return
        from app.cli.widgets.input_bar import InputArea
        try:
            ia = self.screen.query_one(InputArea)
            ia._setLine(f"/{name} ")  # noqa: SLF001
            ia.palette.show(f"/{name} ")
            ia.chatInput.focus()
        except Exception:
            pass

    def action_regenerate(self) -> None:
        self.notify("Regenerate not supported by runtime yet", severity="warning")

    # ── Approval overlay ────────────────────────────────────────────────
    def showApprovalDialog(self, approval) -> None:
        def onResult(decision: object) -> None:
            am = getApprovalManager()
            if decision == "approve":
                am.approve(approval.approval_id)
            else:
                am.reject(approval.approval_id)
            self._refreshConversation()
        self.push_screen(ApprovalDialog(approval), onResult)

    # ── Refresh helpers ─────────────────────────────────────────────────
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
    """Entry point for the Textual CLI."""
    app = SJTUClawApp()
    app.run()


if __name__ == "__main__":
    main()
