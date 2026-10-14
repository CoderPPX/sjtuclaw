"""Small DTOs for non-agent auxiliary model calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass
class AuxiliaryStreamDelta:
    type: Literal["text", "done"]
    text: str = ""
    stop_reason: str = "end_turn"
