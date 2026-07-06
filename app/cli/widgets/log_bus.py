"""In-process log bus: captures CLI debug logs for the Logs tab."""

from __future__ import annotations

import sys
from typing import Callable


class LogBus:
    """Thread-safe-ish log buffer with subscribers. Bounded ring buffer."""

    def __init__(self, capacity: int = 500) -> None:
        self._capacity: int = capacity
        self._buffer: list[str] = []
        self._subscribers: list[Callable[[str], None]] = []

    def write(self, line: str) -> None:
        if len(self._buffer) >= self._capacity:
            self._buffer.pop(0)
        self._buffer.append(line)
        for sub in self._subscribers:
            try:
                sub(line)
            except Exception:
                pass

    def subscribe(self, callback: Callable[[str], None]) -> None:
        self._subscribers.append(callback)

    @property
    def buffer(self) -> list[str]:
        return list(self._buffer)


_BUS: LogBus | None = None


def getLogBus() -> LogBus:
    global _BUS
    if _BUS is None:
        _BUS = LogBus()
    return _BUS


def log(msg: str) -> None:
    """Emit a debug log line (no API keys, no full prompts)."""
    getLogBus().write(msg)
