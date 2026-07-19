from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Iterator

from agent.tools.ToolCall import ToolCall


@dataclass
class GeneratedImage:
    """A model-generated image (M3). Either raw bytes or a URL."""
    mime_type: str = "image/png"
    data: bytes | None = None
    url: str | None = None


@dataclass
class ChatResponse:
    """Provider-agnostic response from an LLM call."""

    assistant_message: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"  # end_turn, stop, max_tokens, tool_use
    images: list[GeneratedImage] = field(default_factory=list)


@dataclass
class StreamDelta:
    """One chunk emitted by a streaming LLM call.

    type:
        "text"      — a piece of assistant text (field: text)
        "tool_call" — a fully-assembled tool call (fields: tool_call_id,
                      tool_name, arguments). Emitted after the text stream
                      ends, once per tool call.
        "done"      — stream finished (field: stop_reason)
    """

    type: str
    text: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    stop_reason: str = "end_turn"
    image: GeneratedImage | None = None
