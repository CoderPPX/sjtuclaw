"""Conversation message container with auto-scroll."""

from __future__ import annotations

import asyncio
from typing import Any

from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Static
from textual.reactive import reactive
from textual import work

from agent.runtime.Messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)
from app.cli.runtime import (
    getSessionManager, getChatService, getMemoryStore,
    getSkillRegistry, getSchedulerManager,
)
from app.cli.widgets.message_widgets import (
    UserMessageWidget, AssistantMessageWidget, StreamingMessageWidget,
    ToolCallWidget, ToolResultWidget, SystemMessageWidget, ApprovalWidget,
)
from app.cli.widgets.sidebar import CliSidebar


class ConversationView(Static):
    """Main conversation panel showing all messages."""

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="msg-list")
        yield Static(id="waiting-dot", classes="hidden")

    def on_mount(self) -> None:
        self.set_interval(0.5, self._refresh)

    def _refresh(self) -> None:
        sm = getSessionManager()
        cur = sm.current()
        if cur is None:
            return
        vs = self.query_one("#msg-list", VerticalScroll)
        messages = cur.conversation.getMessages()
        # Count existing widgets vs message count
        existing = len(list(vs.query("*")))
        if existing == len(messages):
            return
        # Rebuild
        vs.remove_children()
        for msg in messages:
            w = self._widgetFor(msg)
            if w:
                vs.mount(w)
        vs.scroll_end(animate=False)

    def _widgetFor(self, msg: BaseMessage) -> Any:
        if isinstance(msg, UserMessage):
            return UserMessageWidget(content=msg.content)
        elif isinstance(msg, AssistantMessage):
            return AssistantMessageWidget(content=msg.content)
        elif isinstance(msg, ToolCallMessage):
            args_str = str(msg.arguments)
            return ToolCallWidget(tool_name=msg.tool_name, arguments=args_str)
        elif isinstance(msg, ToolResultMessage):
            return ToolResultWidget(result=msg.result, is_error=msg.is_error)
        else:
            content = msg.content[:80] if msg.content else "[empty]"
            return SystemMessageWidget(content=content)

    @work(thread=True)
    async def sendMessage(self, text: str) -> None:
        """Send message via ChatService."""
        cs = getChatService()
        sm = getSessionManager()
        try:
            reply = cs.send(text)
            self._refresh()
            # Also refresh sidebar
            parent = self.cli_sidebar
            if parent:
                parent.refresh_all()
        except Exception as e:
            vs = self.query_one("#msg-list", VerticalScroll)
            vs.mount(SystemMessageWidget(content=f"Error: {e}"))

    @property
    def cli_sidebar(self) -> CliSidebar | None:
        screen = self.app.screen
        return screen.query(CliSidebar).first() if hasattr(screen, "query") else None
