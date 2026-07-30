from dataclasses import dataclass

from agent.runtime.Messages import BaseMessage, SystemMessage, UserMessage


@dataclass(frozen=True)
class TurnSpan:
    """A complete provider-safe conversation turn in ``[start, end)`` form."""

    start: int
    end: int


def _isAttachmentPresentation(message: BaseMessage) -> bool:
    return (
        isinstance(message, SystemMessage)
        and isinstance(message.content, str)
        and message.content.startswith("[Attachment id=")
    )


def conversationTurnSpans(messages: list[BaseMessage]) -> list[TurnSpan]:
    """Split history into complete user-led turns without breaking tool chains.

    A turn starts with a real ``UserMessage`` and continues until the next
    ``UserMessage``.  One-time attachment presentation messages immediately
    before a user message travel with that following turn.  Any legacy prefix
    before the first user message is included in the first turn so advancing a
    compaction cursor can never strand it.
    """
    if not messages:
        return []

    starts: list[int] = []
    for index, message in enumerate(messages):
        if not isinstance(message, UserMessage):
            continue
        start = index
        lower_bound = starts[-1] + 1 if starts else 0
        while start > lower_bound and _isAttachmentPresentation(messages[start - 1]):
            start -= 1
        if not starts:
            start = 0
        starts.append(start)

    if not starts:
        return [TurnSpan(0, len(messages))]

    return [
        TurnSpan(start, starts[index + 1] if index + 1 < len(starts) else len(messages))
        for index, start in enumerate(starts)
    ]


def recentTurnStart(messages: list[BaseMessage], keep_recent_turns: int) -> int:
    """Return the start index of the latest ``keep_recent_turns`` whole turns."""
    if keep_recent_turns <= 0:
        return len(messages)
    spans = conversationTurnSpans(messages)
    if len(spans) <= keep_recent_turns:
        return 0
    return spans[-keep_recent_turns].start


def safeRecentStart(messages: list[BaseMessage], max_recent_messages: int) -> int:
    """Return a provider-safe start index for a recent conversation window.

    Tool-calling providers expect the visible conversation to preserve complete
    user -> assistant tool_use -> user tool_result chains. A plain "last N
    messages" slice can start in the middle of such a chain when one user turn
    contains many tool calls, producing invalid Anthropic/OpenAI-compatible
    requests. Prefer the nearest real UserMessage at or before the naive start.
    """
    if max_recent_messages <= 0 or len(messages) <= max_recent_messages:
        return 0

    start = len(messages) - max_recent_messages
    while start > 0 and not isinstance(messages[start], UserMessage):
        start -= 1
    return start
