"""Search provider factory - maps config/search.json ``provider`` -> client.

Adding a new provider (Brave/Serper/Bing) means implementing
:class:`SearchProvider` and adding one registry entry here; the tool, the
runner and the runtime wiring never change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent.integrations.search.SearchProvider import (
    SearchError,
    SearchProvider,
)

if TYPE_CHECKING:
    from agent.integrations.search.SearchConfig import SearchConfig


def createSearchProvider(config: "SearchConfig") -> SearchProvider:
    """Build the provider named by ``config.provider`` (default tavily).

    ``config.base_url`` left empty selects the provider's default endpoint.
    """
    provider_name = (config.provider or "tavily").strip().lower()
    if provider_name == "tavily":
        from agent.integrations.search.TavilyClient import (
            DEFAULT_TAVILY_BASE_URL,
            TavilyClient,
        )

        return TavilyClient(
            api_key=config.api_key,
            base_url=config.base_url or DEFAULT_TAVILY_BASE_URL,
            timeout=config.timeout,
            max_results=config.max_results,
        )
    if provider_name == "brave":
        from agent.integrations.search.BraveClient import (
            DEFAULT_BRAVE_BASE_URL,
            BraveClient,
        )

        return BraveClient(
            api_key=config.api_key,
            base_url=config.base_url or DEFAULT_BRAVE_BASE_URL,
            timeout=config.timeout,
            max_results=config.max_results,
        )
    raise SearchError(
        "unknown_provider",
        f"unknown search provider {config.provider!r}; supported: 'tavily', 'brave'",
    )
