"""Message widgets — one per message type (not all markdown)."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Markdown, Static


class MsgBase(Vertical):
    """Base for all message widgets."""

    DEFAULT_CSS = """
    MsgBase { width: 1fr; margin: 0 0 1 0; padding: 0 1; }
    """


class UserMessageWidget(MsgBase):
    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static("You", classes="msg-label user-label")
        yield Static(self._content, classes="msg-content user-content")


class AssistantMessageWidget(MsgBase):
    """Markdown-rendered assistant message."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static("SJTUClaw", classes="msg-label asst-label")
        yield Markdown(self._content, classes="msg-content asst-content")

    def updateContent(self, content: str) -> None:
        self._content = content
        try:
            self.query_one(Markdown).update(content)
        except Exception:
            pass


class StreamingMessageWidget(MsgBase):
    """Assistant message updated incrementally during streaming."""

    def __init__(self) -> None:
        super().__init__()
        self._text = ""

    def compose(self) -> ComposeResult:
        yield Static("SJTUClaw", classes="msg-label asst-label")
        yield Markdown("", classes="msg-content asst-content")

    def appendText(self, text: str) -> None:
        self._text += text
        try:
            self.query_one(Markdown).update(self._text)
        except Exception:
            pass

    def finalize(self) -> str:
        return self._text


class ToolCallWidget(MsgBase):
    def __init__(self, tool_name: str, arguments: str) -> None:
        super().__init__()
        self._tool_name = tool_name
        self._arguments = arguments

    def compose(self) -> ComposeResult:
        yield Static(f"🔧 {self._tool_name}", classes="msg-label tool-label")
        yield Static(self._arguments, classes="msg-content tool-content")


class ToolResultWidget(MsgBase):
    def __init__(self, result: str, is_error: bool = False) -> None:
        super().__init__()
        self._result = result
        self._is_error = is_error

    def compose(self) -> ComposeResult:
        label = "📄 Observation" if not self._is_error else "⚠️ Tool Error"
        yield Static(label, classes="msg-label tool-label")
        text = self._result if len(self._result) <= 2000 else self._result[:2000] + "\n…(truncated)"
        yield Static(text, classes="msg-content tool-content")


class ApprovalMessageWidget(MsgBase):
    """Approval request with Approve / Reject buttons."""

    def __init__(self, tool_name: str, arguments: str, approval_id: str) -> None:
        super().__init__()
        self._tool_name = tool_name
        self._arguments = arguments
        self._approval_id = approval_id
        self._decided: bool = False

    def compose(self) -> ComposeResult:
        yield Static("🔒 Approval Required", classes="msg-label approval-label")
        yield Static(f"Tool: {self._tool_name}", classes="msg-content approval-content")
        yield Static(f"Args: {self._arguments}", classes="msg-content approval-content")
        with Horizontal(classes="approval-buttons"):
            yield Button("Approve [y]", id="btn-approve", variant="success")
            yield Button("Reject [n]", id="btn-reject", variant="error")

    def markDecided(self, approved: bool) -> None:
        self._decided = True
        for b in self.query(Button):
            b.disabled = True
        label = "✓ Approved" if approved else "✗ Rejected"
        try:
            self.query_one(".approval-label", Static).update(f"🔒 {label}")
        except Exception:
            pass


class SystemMessageWidget(MsgBase):
    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static(f"ℹ️ {self._content}", classes="msg-label system-label")


class ErrorMessageWidget(MsgBase):
    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static("⚠️ Error", classes="msg-label error-label")
        yield Static(self._content, classes="msg-content error-content")
