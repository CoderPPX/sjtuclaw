"""Conversation panel — incremental rendering, streaming, auto-scroll."""

from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static
from textual import work

from agent.runtime.Messages import (
    AssistantMessage, BaseMessage, ToolCallMessage, ToolResultMessage, UserMessage,
)
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent, AssistantDoneEvent, StatusEvent,
    ToolCallEvent, ToolResultEvent,
)
from app.cli.runtime import getChatService, getSessionManager
from app.cli.widgets.message_widgets import (
    AssistantMessageWidget, ErrorMessageWidget, StreamingMessageWidget,
    SystemMessageWidget, ToolCallWidget, ToolResultWidget, UserMessageWidget,
)


class ConversationView(Static):
    """Main conversation panel. Renders one widget per message, incrementally,
    and streams assistant replies token-by-token."""

    def __init__(self) -> None:
        super().__init__()
        self._renderedCount: int = 0
        self._renderedSessionId: str | None = None
        self._streamingWidget: StreamingMessageWidget | None = None

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="msg-list")

    def on_mount(self) -> None:
        self.refreshMessages()

    def refreshMessages(self) -> None:
        """Incrementally sync displayed widgets with the current session's messages."""
        sm = getSessionManager()
        cur = sm.current()
        vs = self.query_one("#msg-list", VerticalScroll)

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
        if len(messages) < self._renderedCount:
            vs.remove_children()
            self._renderedCount = 0

        for msg in messages[self._renderedCount:]:
            widget = self._widgetFor(msg)
            if widget is not None:
                vs.mount(widget)
        self._renderedCount = len(messages)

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
        vs = self.query_one("#msg-list", VerticalScroll)
        vs.mount(ErrorMessageWidget(content=text))
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    # ── Streaming UI hooks (run on the UI thread via call_from_thread) ──
    def beginStreaming(self) -> None:
        """Mount an empty streaming widget and scroll to it."""
        vs = self.query_one("#msg-list", VerticalScroll)
        self._streamingWidget = StreamingMessageWidget()
        vs.mount(self._streamingWidget)
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    def appendStreamDelta(self, text: str) -> None:
        if self._streamingWidget is not None:
            self._streamingWidget.appendText(text)
            vs = self.query_one("#msg-list", VerticalScroll)
            try:
                vs.scroll_end(animate=False)
            except Exception:
                pass

    def endStreaming(self) -> None:
        """Replace the streaming widget with the final AssistantMessageWidget."""
        vs = self.query_one("#msg-list", VerticalScroll)
        if self._streamingWidget is not None:
            try:
                self._streamingWidget.remove()
            except Exception:
                pass
            self._streamingWidget = None
        # The final AssistantMessage is already in the conversation history;
        # refreshMessages will mount it as a normal AssistantMessageWidget.
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    def appendToolCall(self, tool_name: str, arguments: str) -> None:
        vs = self.query_one("#msg-list", VerticalScroll)
        vs.mount(ToolCallWidget(tool_name=tool_name, arguments=arguments))
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    def appendToolResult(self, result: str, is_error: bool) -> None:
        vs = self.query_one("#msg-list", VerticalScroll)
        vs.mount(ToolResultWidget(result=result, is_error=is_error))
        try:
            vs.scroll_end(animate=False)
        except Exception:
            pass

    @work(thread=True, exclusive=True, name="send-message")
    def sendMessage(self, text: str) -> None:
        """Send a message via ChatService with streaming (runs in worker thread)."""
        app = self.app
        cs = getChatService()

        def on_event(ev: Any) -> None:
            if isinstance(ev, StatusEvent):
                app.call_from_thread(self._set_status, ev.status)
                if ev.status == "Streaming":
                    app.call_from_thread(self.beginStreaming)
            elif isinstance(ev, AssistantDeltaEvent):
                app.call_from_thread(self.appendStreamDelta, ev.text)
            elif isinstance(ev, AssistantDoneEvent):
                app.call_from_thread(self.endStreaming)
            elif isinstance(ev, ToolCallEvent):
                app.call_from_thread(self.appendToolCall, ev.tool_name, str(ev.arguments))
            elif isinstance(ev, ToolResultEvent):
                app.call_from_thread(self.appendToolResult, ev.result, ev.is_error)

        try:
            app.call_from_thread(self._set_status, "Thinking")
            reply = cs.sendStream(text, on_event)
            app.call_from_thread(self._after_send)
        except Exception as exc:
            app.call_from_thread(self.appendError, f"{exc}")
            app.call_from_thread(self._set_status, "Error")
            app.call_from_thread(self._after_send)

    @work(thread=True, exclusive=True, name="send-skill")
    def sendMessageWithSkill(self, text: str, skill_name: str) -> None:
        """Send a message with an explicit skill applied (streaming)."""
        app = self.app
        cs = getChatService()

        def on_event(ev: Any) -> None:
            if isinstance(ev, StatusEvent):
                app.call_from_thread(self._set_status, ev.status)
                if ev.status == "Streaming":
                    app.call_from_thread(self.beginStreaming)
            elif isinstance(ev, AssistantDeltaEvent):
                app.call_from_thread(self.appendStreamDelta, ev.text)
            elif isinstance(ev, AssistantDoneEvent):
                app.call_from_thread(self.endStreaming)
            elif isinstance(ev, ToolCallEvent):
                app.call_from_thread(self.appendToolCall, ev.tool_name, str(ev.arguments))
            elif isinstance(ev, ToolResultEvent):
                app.call_from_thread(self.appendToolResult, ev.result, ev.is_error)

        try:
            app.call_from_thread(self._set_status, "Thinking")
            reply = self._agentRunSkill(cs, text, skill_name, on_event)
            app.call_from_thread(self._after_send)
        except Exception as exc:
            app.call_from_thread(self.appendError, f"{exc}")
            app.call_from_thread(self._set_status, "Error")
            app.call_from_thread(self._after_send)

    def _agentRunSkill(self, cs: Any, text: str, skill_name: str, on_event: Any) -> str:
        """Run a skill turn via streaming. ChatService.sendStream doesn't take
        skill_name, so drive AgentRuntime.runStream directly through the
        session the ChatService would use."""
        sm = getSessionManager()
        cur = sm.current()
        if cur is None:
            from agent.providers.LLMClient import LLMError
            raise LLMError("No active session")
        from app.cli.runtime import getRuntime
        return getRuntime().runStream(cur.session_id, text, on_event, skill_name=skill_name)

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
        from app.cli.widgets.input_bar import InputArea
        try:
            inp = self.screen.query_one(InputArea)
            inp.enableInput()
        except Exception:
            pass
        self._set_status("Idle")
