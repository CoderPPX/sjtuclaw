"""Stable project events emitted by the PydanticAI ConversationRunner."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunActivityEvent:
    """Run lifecycle/response boundaries, without exposing private reasoning."""

    run_id: str
    phase: str
    started_at: str
    status: str = "running"
    duration_ms: int = 0


@dataclass
class RunRetryEvent:
    run_id: str
    request_seq: int
    attempt: int
    max_retries: int


@dataclass
class AssistantDeltaEvent:
    """Incremental assistant text (one token/fragment)."""

    text: str


@dataclass
class AssistantDoneEvent:
    """Final full assistant text for this LLM turn."""

    text: str
    ui_message: dict[str, Any] | None = None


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
    risk_hint (Phase 3) is a non-empty advisory warning for notable operations
    (rm -rf, sudo, ...) so the card can flag danger; "" when nothing notable.
    """

    approval_id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_hint: str = ""


@dataclass
class ApprovalExpiredEvent:
    """An approval nobody answered before the configured timeout ran out.

    The tool is denied exactly as if the user had rejected it; this tells the
    frontend so the card goes away with a reason instead of the browser alone
    deciding the wait is over.
    """

    approval_id: str
    tool_name: str
    timeout_seconds: int


@dataclass
class ApprovalAutoApprovedEvent:
    """A write/shell tool was auto-approved (by mode or allow-rule) and ran
    without a prompt (Phase 2). Emitted for transparency so the UI can show the
    decision wasn't a silent bypass - the user still sees what ran and why.
    """

    approval_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str


@dataclass
class ImageEvent:
    """A model-generated image was persisted as a session attachment (M3)."""
    attachment_id: str
    filename: str
    mime_type: str


@dataclass
class AskUserRequiredEvent:
    """The agent asked the user a question and is waiting for an answer.

    The frontend renders a question card (with optional multiple-choice
    options and/or free text); the agent loop blocks until the user answers
    via /asks/{id}/answer or the timeout expires. tool_call_id lets the
    frontend clear the card when the matching tool_result finally arrives.
    """

    ask_id: str
    tool_call_id: str
    question: str
    options: list[str]
    allow_chat: bool


RuntimeEvent = (
    RunActivityEvent | RunRetryEvent | AssistantDeltaEvent | AssistantDoneEvent | ToolCallEvent | ToolResultEvent
    | StatusEvent | ApprovalRequiredEvent | ApprovalAutoApprovedEvent | ApprovalExpiredEvent | ImageEvent
    | AskUserRequiredEvent
)
