"""Search result model + provider abstraction.

The web_search tool never talks HTTP itself: it goes through a
``SearchProvider`` so Tavily/Brave/Serper/Bing can be swapped by config
(``provider`` key in config/search.json) without touching the tool.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class SearchResult:
    """One normalized search hit (title/url/summary kept for citations)."""

    title: str
    url: str
    snippet: str
    published_date: str = ""


class SearchError(Exception):
    """Raised for HTTP/parse errors from the search provider.

    ``code`` is one of: ``invalid_token`` (401/403), ``timeout``,
    ``http_error``, ``invalid_json``; ``message`` is human-readable and is
    what the tool surfaces to the LLM as an error observation.
    """

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class SearchProvider(ABC):
    """Uniform search interface (tools call it via asyncio.to_thread)."""

    @abstractmethod
    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        time_range: str | None = None,
        language: str | None = None,
    ) -> list[SearchResult]:
        """Run a web search and return normalized results.

        ``time_range`` is an optional recency window (day/week/month/year);
        ``language`` is part of the portable interface (Brave/Serper consume
        it natively) - providers that auto-detect may ignore it.
        """
