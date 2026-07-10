"""Events emitted by AgentRuntime.runStream() for UI streaming."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AssistantDeltaEvent:
    """Incremental assistant text (one token/fragment)."""

    text: str


@dataclass
class AssistantDoneEvent:
    """Final full assistant text for this LLM turn."""

    text: str


@dataclass
class ToolCallEvent:
    """The LLM requested a tool call."""

    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]


@dataclass
class ToolResultEvent:
    """A tool finished executing."""

    tool_call_id: str
    tool_name: str
    result: str
    is_error: bool = False


@dataclass
class StatusEvent:
    """Runtime status change (Idle/Thinking/Streaming/Calling Tool/...)."""

    status: str


@dataclass
class ApprovalRequiredEvent:
    """A write/shell tool needs user approval before it runs (README §8.5).

    The frontend shows an approve/reject prompt; the agent loop blocks until
    the user decides (via /approvals/{id}/approve|reject) or the timeout expires.
    """

    approval_id: str
    tool_name: str
    arguments: dict[str, Any]


RuntimeEvent = (
    AssistantDeltaEvent | AssistantDoneEvent | ToolCallEvent | ToolResultEvent
    | StatusEvent | ApprovalRequiredEvent
)
