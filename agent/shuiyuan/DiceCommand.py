"""Dice roll command detection and execution.

Pattern: ``roll NdM`` or ``投掷 NdM``  ->  N random integers in [0, M).

The result is generated in code, so the LLM never fabricates numbers.
The command may be preceded by an @-mention (``@user roll 2d6``) – the
mention target is extracted so the caller can decide whether to act.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

_DICE_RE = re.compile(
    r'^\s*(?:投掷|roll)\s+(\d+)\s*d\s*(\d+)\s*$', re.IGNORECASE
)
_AT_RE = re.compile(r'^@(\S+)')


@dataclass
class DiceMatch:
    nums: int
    max_val: int
    mentioned: str | None = None  # username if @someone present; None if bare roll


def detectDice(text: str) -> DiceMatch | None:
    for line in text.splitlines():
        stripped = line.strip()
        body = stripped
        mentioned: str | None = None

        # Extract leading @-mention if present
        m_at = _AT_RE.match(stripped)
        if m_at:
            mentioned = m_at.group(1)
            body = stripped[m_at.end():].strip()

        m = _DICE_RE.match(body)
        if m:
            nums = int(m.group(1))
            max_val = int(m.group(2))
            if nums < 1 or max_val < 1:
                continue
            return DiceMatch(nums=nums, max_val=max_val, mentioned=mentioned)
    return None


def rollDice(match: DiceMatch) -> str:
    """Roll a single DiceMatch and return ``:game_die: <n1> <n2> ...``."""
    results = [str(random.randint(0, match.max_val - 1)) for _ in range(match.nums)]
    return f":game_die: {' '.join(results)}"
