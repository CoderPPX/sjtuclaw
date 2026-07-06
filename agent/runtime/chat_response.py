from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

from agent.tools.tool_call import ToolCall


@dataclass
class ChatResponse:
    """Provider-agnostic response from an LLM call."""

    assistant_message: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"  # end_turn, stop, max_tokens, tool_use
