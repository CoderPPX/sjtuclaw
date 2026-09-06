"""Web search integration - provider-abstraction layer for web_search.

Public surface:
  - :class:`SearchConfig` / :func:`loadSearchConfig` - config/search.json
  - :class:`SearchProvider` / :class:`SearchResult` / :class:`SearchError`
  - :func:`createSearchProvider` - provider factory (tavily today)
  - :class:`SearchCache` - 10-minute TTL query cache
  - :func:`formatSearchObservation` / :func:`formatErrorObservation`
"""

from agent.integrations.search.SearchConfig import (
    SEARCH_CONFIG_PATH,
    SearchConfig,
    SearchConfigError,
    loadSearchConfig,
)
from agent.integrations.search.SearchProvider import (
    SearchError,
    SearchProvider,
    SearchResult,
)
from agent.integrations.search.SearchFactory import createSearchProvider
from agent.integrations.search.SearchCache import SearchCache
from agent.integrations.search.SearchParser import (
    formatErrorObservation,
    formatSearchObservation,
)

__all__ = [
    "SEARCH_CONFIG_PATH",
    "SearchConfig",
    "SearchConfigError",
    "loadSearchConfig",
    "SearchError",
    "SearchProvider",
    "SearchResult",
    "createSearchProvider",
    "SearchCache",
    "formatErrorObservation",
    "formatSearchObservation",
]
