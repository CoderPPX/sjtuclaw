"""Brave Search provider - GET {base_url}/res/v1/web/search.

Implements :class:`SearchProvider` for https://api.search.brave.com with the
``X-Subscription-Token`` header. Mirrors :class:`TavilyClient` (shared lock,
10-minute TTL cache, tools call via ``asyncio.to_thread``).

Mapping to the portable interface: ``max_results`` -> ``count`` (API cap 20),
``time_range`` -> ``freshness`` (pd/pw/pm/py), ``language`` -> ``search_lang``
(Brave consumes it natively, unlike Tavily).
"""

from __future__ import annotations

import html
import re
import threading
from typing import Any

import httpx
from agent.providers.ProxyEnvironment import httpClientOptions

from agent.integrations.search.SearchCache import SearchCache
from agent.integrations.search.SearchConfig import TAVILY_TIME_RANGES
from agent.integrations.search.SearchProvider import SearchResult, SearchError

DEFAULT_BRAVE_BASE_URL = "https://api.search.brave.com"

#: Portable recency window -> Brave ``freshness`` parameter.
_FRESHNESS = {"day": "pd", "d": "pd", "week": "pw", "w": "pw",
              "month": "pm", "m": "pm", "year": "py", "y": "py"}

#: Brave wraps matched terms in <strong>; strip it for clean summaries.
_STRONG_RE = re.compile(r"</?strong>")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _STRONG_RE.sub("", html.unescape(text or ""))).strip()


class BraveClient:
    """Brave Search implementation of the search provider interface."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BRAVE_BASE_URL,
        timeout: float = 15.0,
        max_results: int = 5,
        transport: httpx.BaseTransport | None = None,
        cache: SearchCache | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self._default_max_results = max(1, int(max_results))
        self._cache = cache if cache is not None else SearchCache()
        self._lock = threading.Lock()
        self._client = httpx.Client(
            **httpClientOptions(transport=transport),
            base_url=self._base_url,
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": self._api_key,
            },
            follow_redirects=True,
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        with self._lock:
            self._client.close()

    # ── SearchProvider interface ─────────────────────────────────────────

    def search(
        self,
        query: str,
        *,
        max_results: int | None = None,
        time_range: str | None = None,
        language: str | None = None,
    ) -> list[SearchResult]:
        """Search via Brave; errors raise :class:`SearchError`."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise SearchError("invalid_param", "query must not be empty")
        limit = max(1, min(
            int(max_results if max_results is not None else self._default_max_results),
            20,
        ))
        freshness = None
        if time_range:
            window = time_range.strip().lower()
            if window not in TAVILY_TIME_RANGES:
                raise SearchError(
                    "invalid_param",
                    f"invalid time_range {time_range!r}; "
                    "expected one of day/week/month/year (or d/w/m/y)",
                )
            freshness = _FRESHNESS[window]

        cache_key = (cleaned, limit, freshness, language)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        with self._lock:
            results = self._searchLocked(cleaned, limit, freshness, language)
        self._cache.put(cache_key, results)
        return results

    # ── private helpers (assume self._lock is held) ─────────────────────

    def _searchLocked(
        self,
        query: str,
        max_results: int,
        freshness: str | None,
        language: str | None,
    ) -> list[SearchResult]:
        params: dict[str, Any] = {"q": query, "count": max_results}
        if freshness:
            params["freshness"] = freshness
        if language:
            params["search_lang"] = language
        try:
            response = self._client.get("/res/v1/web/search", params=params)
        except httpx.TimeoutException as e:
            raise SearchError("timeout", f"brave timeout: {e}") from e
        except httpx.HTTPError as e:
            raise SearchError("http_error", f"brave request failed: {e}") from e

        if response.status_code in (401, 403):
            raise SearchError(
                "invalid_token",
                "brave subscription token is invalid or expired; "
                "update 'api_key' in config/search.json",
                status_code=response.status_code,
            )
        if response.status_code == 429:
            raise SearchError(
                "http_error",
                "brave rate limit exceeded (free tier allows 1 query/second); retry shortly",
                status_code=429,
            )
        if response.status_code >= 400:
            raise SearchError(
                "http_error",
                f"brave error (status {response.status_code})",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except ValueError:
            raise SearchError(
                "invalid_json",
                f"brave returned non-JSON (status {response.status_code})",
                status_code=response.status_code,
            )
        if not isinstance(payload, dict):
            raise SearchError(
                "invalid_json",
                "brave returned an unexpected payload shape",
                status_code=response.status_code,
            )

        results: list[SearchResult] = []
        for item in (payload.get("web") or {}).get("results") or []:
            if not isinstance(item, dict):
                continue
            title = _clean(str(item.get("title") or ""))
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=_clean(str(item.get("description") or "")),
                published_date=str(item.get("page_age") or item.get("age") or ""),
            ))
        return results
