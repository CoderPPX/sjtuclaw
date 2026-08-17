"""Small DTOs for non-agent auxiliary model calls."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuxiliaryStreamDelta:
    type: str
    text: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    stop_reason: str = "end_turn"
