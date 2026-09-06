"""Tiny TTL query cache for web search results.

Flow per WebSearch.md: Query -> Cache -> hit ? return : provider. An
in-memory cache is enough here - the provider client is a process-wide
singleton, so one TTL map avoids hammering the API (or the rate limit)
when the model retries the same query within a conversation.
"""

from __future__ import annotations

import threading
import time
from typing import Any

DEFAULT_SEARCH_CACHE_TTL = 600.0  # 10 minutes, per prompts/WebSearch.md


class SearchCache:
    """Thread-safe TTL cache keyed on (query, max_results, time_range, language)."""

    def __init__(self, ttl_seconds: float = DEFAULT_SEARCH_CACHE_TTL) -> None:
        self._ttl = float(ttl_seconds)
        self._lock = threading.Lock()
        self._entries: dict[tuple[Any, ...], tuple[float, list[Any]]] = {}

    def get(self, key: tuple[Any, ...]) -> list[Any] | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            stored_at, results = entry
            if time.monotonic() - stored_at > self._ttl:
                del self._entries[key]
                return None
            return list(results)

    def put(self, key: tuple[Any, ...], results: list[Any]) -> None:
        with self._lock:
            self._entries[key] = (time.monotonic(), list(results))

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
