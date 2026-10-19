"""Tavily search provider - POST {base_url}/search with a Bearer API key.

Implements :class:`SearchProvider` for https://api.tavily.com. The client is
shared across runs (one instance per process via the runtime wiring), so the
public API serializes on an internal ``threading.Lock``; tools call it via
``asyncio.to_thread`` and the lock contends in worker threads only.

The 10-minute query cache lives inside the client (flow: Query -> Cache ->
hit ? return : HTTP) so retries of the same query within the TTL never reach
the network.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx
from agent.providers.ProxyEnvironment import httpClientOptions

from agent.integrations.search.SearchCache import SearchCache
from agent.integrations.search.SearchConfig import TAVILY_TIME_RANGES
from agent.integrations.search.SearchProvider import SearchResult, SearchError

_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

DEFAULT_TAVILY_BASE_URL = "https://api.tavily.com"


class TavilyClient:
    """Tavily implementation of the search provider interface."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_TAVILY_BASE_URL,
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
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "User-Agent": _BROWSER_UA,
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
        """Search via Tavily; errors raise :class:`SearchError`.

        ``language`` is accepted for interface compatibility; Tavily
        auto-detects the query language so it is not sent on the wire.
        """
        cleaned = (query or "").strip()
        if not cleaned:
            raise SearchError("invalid_param", "query must not be empty")
        limit = max(1, int(max_results if max_results is not None else self._default_max_results))
        window = None
        if time_range:
            window = time_range.strip().lower()
            if window not in TAVILY_TIME_RANGES:
                raise SearchError(
                    "invalid_param",
                    f"invalid time_range {time_range!r}; "
                    "expected one of day/week/month/year (or d/w/m/y)",
                )

        cache_key = (cleaned, limit, window, language)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        with self._lock:
            results = self._searchLocked(cleaned, limit, window)
        self._cache.put(cache_key, results)
        return results

    # ── private helpers (assume self._lock is held) ─────────────────────

    def _searchLocked(
        self, query: str, max_results: int, time_range: str | None
    ) -> list[SearchResult]:
        body: dict[str, Any] = {"query": query, "max_results": max_results}
        if time_range:
            body["time_range"] = time_range
        try:
            response = self._client.post("/search", json=body)
        except httpx.TimeoutException as e:
            raise SearchError("timeout", f"tavily timeout: {e}") from e
        except httpx.HTTPError as e:
            raise SearchError("http_error", f"tavily request failed: {e}") from e

        if response.status_code in (401, 403):
            raise SearchError(
                "invalid_token",
                "tavily API key is invalid or expired; update 'api_key' in config/search.json",
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            detail = None
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    detail = payload.get("detail")
            except ValueError:
                detail = None
            raise SearchError(
                "http_error",
                str(detail) or f"tavily error (status {response.status_code})",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except ValueError:
            raise SearchError(
                "invalid_json",
                f"tavily returned non-JSON (status {response.status_code})",
                status_code=response.status_code,
            )
        if not isinstance(payload, dict):
            raise SearchError(
                "invalid_json",
                "tavily returned an unexpected payload shape",
                status_code=response.status_code,
            )

        results: list[SearchResult] = []
        for item in payload.get("results") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=str(item.get("content") or "").strip(),
                published_date=str(item.get("published_date") or ""),
            ))
        return results
