"""Conversation panel — incremental rendering, auto-scroll."""

from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static
from textual import work

from agent.runtime.Messages import (
    AssistantMessage, BaseMessage, ToolCallMessage, ToolResultMessage, UserMessage,
)
from app.cli.runtime import getChatService, getSessionManager
from app.cli.widgets.message_widgets import (
    AssistantMessageWidget, ErrorMessageWidget, SystemMessageWidget,
    ToolCallWidget, ToolResultWidget, UserMessageWidget,
)


class ConversationView(Static):
    """Main conversation panel. Renders one widget per message, incrementally."""

    def __init__(self) -> None:
        super().__init__()
        self._renderedCount: int = 0
        self._renderedSessionId: str | None = None

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="msg-list")

    def on_mount(self) -> None:
        self.refreshMessages()

    def refreshMessages(self) -> None:
        """Incrementally sync displayed widgets with the current session's messages."""
        sm = getSessionManager()
        cur = sm.current()
        vs = self.query_one("#msg-list", VerticalScroll)

        # Session switched → full rebuild
        if cur is None:
            vs.remove_children()
            self._renderedCount = 0
            self._renderedSessionId = None
            return
        if cur.session_id != self._renderedSessionId:
            vs.remove_children()
            self._renderedCount = 0
            self._renderedSessionId = cur.session_id

        messages = cur.conversation.getMessages()
        # If history shrank (e.g. /clear), rebuild
        if len(messages) < self._renderedCount:
            vs.remove_children()
            self._renderedCount = 0

        # Mount only new messages
        for msg in messages[self._renderedCount:]:
            widget = self._widgetFor(msg)
            if widget is not None:
                vs.mount(widget)
        self._renderedCount = len(messages)

        # Auto-scroll to bottom
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    def _widgetFor(self, msg: BaseMessage) -> Any:
        if isinstance(msg, UserMessage):
            return UserMessageWidget(content=msg.content)
        if isinstance(msg, AssistantMessage):
            return AssistantMessageWidget(content=msg.content)
        if isinstance(msg, ToolCallMessage):
            return ToolCallWidget(tool_name=msg.tool_name, arguments=str(msg.arguments))
        if isinstance(msg, ToolResultMessage):
            return ToolResultWidget(result=msg.result, is_error=msg.is_error)
        return SystemMessageWidget(content=msg.content[:120])

    def appendError(self, text: str) -> None:
        """Append an error message (used when send fails)."""
        vs = self.query_one("#msg-list", VerticalScroll)
        vs.mount(ErrorMessageWidget(content=text))
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    @work(thread=True, exclusive=True, name="send-message")
    def sendMessage(self, text: str) -> None:
        """Send a message via ChatService (runs in worker thread)."""
        app = self.app
        cs = getChatService()
        try:
            app.call_from_thread(self._set_status, "Thinking")
            reply = cs.send(text)
            app.call_from_thread(self._after_send)
        except Exception as exc:
            app.call_from_thread(self.appendError, f"{exc}")
            app.call_from_thread(self._set_status, "Error")
            app.call_from_thread(self._after_send)

    @work(thread=True, exclusive=True, name="send-skill")
    def sendMessageWithSkill(self, text: str, skill_name: str) -> None:
        """Send a message with an explicit skill applied."""
        app = self.app
        cs = getChatService()
        try:
            app.call_from_thread(self._set_status, "Thinking")
            reply = cs.sendWithSkill(text, skill_name)
            app.call_from_thread(self._after_send)
        except Exception as exc:
            app.call_from_thread(self.appendError, f"{exc}")
            app.call_from_thread(self._set_status, "Error")
            app.call_from_thread(self._after_send)

    def _set_status(self, status: str) -> None:
        try:
            self.app.setStatus(status)
        except Exception:
            pass

    def _after_send(self) -> None:
        """Refresh conversation + sidebar after a send completes."""
        self.refreshMessages()
        try:
            self.app._refreshSidebar()
        except Exception:
            pass
        # Re-enable input
        from app.cli.widgets.input_bar import InputArea
        try:
            inp = self.screen.query_one(InputArea)
            inp.enableInput()
        except Exception:
            pass
        self._set_status("Idle")
