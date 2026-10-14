"""Read-only conversion of pre-native data; never used to execute a run."""
from __future__ import annotations
from typing import Any
from pydantic_ai.messages import (ModelMessage, ModelRequest, ModelResponse, SystemPromptPart,
    TextPart, ToolCallPart, ToolReturnPart, UserPromptPart, TextContent)


def legacyMessagesToHistory(messages: list[dict[str, Any]]) -> tuple[list[ModelMessage], list[int]]:
    history, boundaries = [], []
    for index, item in enumerate(messages):
        kind = item.get("_type", item.get("type", item.get("role", "user")))
        content = item.get("content", "")
        if kind in {"assistant", "error", "tool_call"}:
            parts = []
            if content:
                parts.append(TextPart(content=str(content)))
            if kind == "tool_call":
                parts.append(ToolCallPart(tool_name=item["tool_name"], args=item.get("arguments", {}), tool_call_id=item["tool_call_id"]))
            if kind != "error" and history and isinstance(history[-1], ModelResponse) and not (history[-1].metadata or {}).get("error"):
                history[-1].parts = [*history[-1].parts, *parts]
            else:
                boundaries.append(index)
                history.append(ModelResponse(parts=parts, metadata={"error": True} if kind == "error" else None))
        else:
            if kind == "system":
                part = SystemPromptPart(content=str(content))
            elif kind == "tool_result":
                part = ToolReturnPart(tool_name=item["tool_name"], content=item.get("result", content), tool_call_id=item["tool_call_id"],
                    outcome="failed" if item.get("is_error") else "success", metadata={"images": item.get("images", [])})
            else:
                ids = item.get("attachment_ids", [])
                prompt = [TextContent(content=str(content), metadata={"attachment_ids": ids})] if ids else str(content)
                part = UserPromptPart(content=prompt)
            if history and isinstance(history[-1], ModelRequest):
                history[-1].parts = [*history[-1].parts, part]
            else:
                boundaries.append(index)
                history.append(ModelRequest(parts=[part]))
    boundaries.append(len(messages))
    return history, boundaries


def nativeCursor(boundaries: list[int], legacy_cursor: int, history: list[ModelMessage] | None = None) -> int:
    cursor = max((i for i, start in enumerate(boundaries) if start <= legacy_cursor), default=0)
    if history is not None and cursor < len(history):
        from agent.context.TurnWindow import conversationTurnSpans
        cursor = max((span.start for span in conversationTurnSpans(history) if span.start <= cursor), default=0)
    return cursor


def upgradeStoredHistory(history: list[ModelMessage], legacy_cursor: int) -> tuple[list[ModelMessage], int]:
    """Keep native extras; convert v1's flattened cursor and error sentinel once."""
    counts = [0]
    for message in history:
        count = 0
        for part in message.parts:
            if isinstance(part, (SystemPromptPart, TextPart, ToolCallPart, ToolReturnPart)):
                count += 1
            elif isinstance(part, UserPromptPart):
                from agent.conversations.HistoryCodec import userPromptTextAndIds
                text, ids = userPromptTextAndIds(part.content)
                count += bool(text.strip() or ids)
            if isinstance(part, TextPart) and part.content.startswith("⟦error⟧ "):
                part.content = part.content[len("⟦error⟧ "):]
                message.metadata = {**(message.metadata or {}), "error": True}
        counts.append(counts[-1] + count)
    return history, nativeCursor(counts, legacy_cursor, history)
