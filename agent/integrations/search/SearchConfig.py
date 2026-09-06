"""Web search configuration - config/search.json.

Search provider selection + credentials. Missing file -> defaults (search
disabled, no tool registered); malformed file -> SearchConfigError, matching
the SJTU/Canvas config discipline (CLAUDE.md: clear errors, no silent
fallbacks when the file exists but cannot be parsed).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

SEARCH_CONFIG_PATH = Path("config/search.json")

DEFAULT_TAVILY_BASE_URL = "https://api.tavily.com"

#: Tavily accepts relative windows on the recency of results.
TAVILY_TIME_RANGES = frozenset({"day", "week", "month", "year", "d", "w", "m", "y"})


class SearchConfigError(Exception):
    """Raised when config/search.json is present but malformed."""


@dataclass
class SearchConfig:
    provider: str = "tavily"
    #: Empty = use the selected provider's default endpoint (factory resolves).
    base_url: str = ""
    api_key: str = ""
    timeout: float = 15.0
    max_results: int = 5

    @property
    def hasKey(self) -> bool:
        return bool(self.api_key.strip()) and not self.api_key.strip().startswith("YOUR_")


def loadSearchConfig() -> SearchConfig:
    """Load config/search.json. Returns defaults (search disabled) if missing."""
    if not SEARCH_CONFIG_PATH.is_file():
        return SearchConfig()
    try:
        raw = json.loads(SEARCH_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise SearchConfigError(f"{SEARCH_CONFIG_PATH} is not valid JSON: {e}")
    if not isinstance(raw, dict):
        raise SearchConfigError(f"{SEARCH_CONFIG_PATH} must be a JSON object")

    api_key = str(raw.get("api_key", ""))
    timeout = raw.get("timeout", 15.0)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise SearchConfigError(
            f"{SEARCH_CONFIG_PATH}: 'timeout' must be a positive number"
        )
    max_results = raw.get("max_results", 5)
    if not isinstance(max_results, int) or isinstance(max_results, bool) or max_results <= 0:
        raise SearchConfigError(
            f"{SEARCH_CONFIG_PATH}: 'max_results' must be a positive integer"
        )
    provider = str(raw.get("provider", "tavily")).strip().lower()
    if not provider:
        raise SearchConfigError(f"{SEARCH_CONFIG_PATH}: 'provider' must be a non-empty string")

    return SearchConfig(
        provider=provider,
        base_url=str(raw.get("base_url", "")).rstrip("/"),
        api_key=api_key,
        timeout=float(timeout),
        max_results=int(max_results),
    )
