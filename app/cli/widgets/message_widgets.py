"""Different message widget types for the conversation."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import Static, Markdown
from textual.containers import Horizontal, Vertical


class UserMessageWidget(Static):
    """Blue-ish user message bubble."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static(f"[bold]You[/bold]", classes="msg-label user-label")
        yield Static(self._content, classes="msg-content user-content")


class AssistantMessageWidget(Static):
    """Markdown-rendered assistant message."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static("[bold]SJTUClaw[/bold]", classes="msg-label asst-label")
        yield Markdown(self._content, classes="msg-content asst-content")


class StreamingMessageWidget(Static):
    """Assistant message that updates incrementally."""

    def __init__(self) -> None:
        super().__init__()
        self._text = ""

    def compose(self) -> ComposeResult:
        yield Static("[bold]SJTUClaw[/bold]", classes="msg-label asst-label")
        yield Markdown(self._text, classes="msg-content asst-content")

    def append(self, text: str) -> None:
        self._text += text
        md = self.query_one(".asst-content", Markdown)
        if md:
            md.update(self._text)


class ToolCallWidget(Static):
    """Tool call display."""

    def __init__(self, tool_name: str, arguments: str) -> None:
        super().__init__()
        self._tool_name = tool_name
        self._arguments = arguments

    def compose(self) -> ComposeResult:
        yield Static(f"🔧 [bold]{self._tool_name}[/bold]({self._arguments})", classes="msg-label tool-label")
        yield Static(self._arguments, classes="msg-content tool-content")


class ToolResultWidget(Static):
    """Tool result display."""

    def __init__(self, result: str, is_error: bool = False) -> None:
        super().__init__()
        self._result = result
        self._is_error = is_error

    def compose(self) -> ComposeResult:
        label = "📄 [bold]Tool Result[/bold]" if not self._is_error else "⚠️ [bold]Tool Error[/bold]"
        yield Static(label, classes="msg-label tool-label")
        yield Static(self._result[:500], classes="msg-content tool-content")


class ApprovalWidget(Static):
    """Approval request display."""

    def __init__(self, tool_name: str, arguments: str, approval_id: str) -> None:
        super().__init__()
        self._tool_name = tool_name
        self._arguments = arguments
        self._approval_id = approval_id
        self._approved: bool | None = None

    def compose(self) -> ComposeResult:
        yield Static("🔒 [bold]Approval Required[/bold]", classes="msg-label approval-label")
        yield Static(f"Tool: {self._tool_name}", classes="msg-content approval-content")
        yield Static(f"Arguments: {self._arguments}", classes="msg-content approval-content")


class SystemMessageWidget(Static):
    """System message (memory, summary, errors)."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static(f"ℹ️ {self._content}", classes="msg-label system-label")
