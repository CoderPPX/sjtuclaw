"""Parser: normalize SearchResult lists into LLM-readable observation text.

Per prompts/WebSearch.md the provider JSON is never handed to the model
directly - the parser turns hits into a uniform, citable observation
(``[1]``, ``[2]`` ... keep Title/URL/Summary) and renders the structured
error observations ("Search Failed" / "Authentication Failed" /
"Search Timeout") the tool returns when a search cannot complete.
"""

from __future__ import annotations

from agent.integrations.search.SearchProvider import SearchResult, SearchError

_OBSERVATION_HEADER = "=" * 32
_OBSERVATION_SEPARATOR = "-" * 40

#: SearchError.code -> the observation headline required by WebSearch.md.
_ERROR_HEADLINES = {
    "invalid_token": "Authentication Failed",
    "timeout": "Search Timeout",
    "invalid_param": "Search Failed",
    "http_error": "Search Failed",
    "invalid_json": "Search Failed",
    "unknown_provider": "Search Failed",
}


def errorHeadline(code: str) -> str:
    """Map a SearchError code to its observation headline."""
    return _ERROR_HEADLINES.get(code, "Search Failed")


def formatErrorObservation(error: SearchError) -> str:
    """Render a failed search as a structured error observation."""
    return f"{errorHeadline(error.code)}: {error.message}"


def formatSearchObservation(query: str, results: list[SearchResult]) -> str:
    """Render a successful search as a numbered, citable observation."""
    if not results:
        return (
            "Search Results (query=\"{q}\", 0 results)\n"
            "{line}\n"
            "No results found. Try rephrasing the query or using fewer keywords."
        ).format(q=query, line=_OBSERVATION_HEADER)
    lines = [
        'Search Results (query="{q}", {n} results)'.format(q=query, n=len(results)),
        _OBSERVATION_HEADER,
    ]
    for index, result in enumerate(results, start=1):
        lines.append(f"[{index}] {result.title}")
        lines.append(f"    URL: {result.url}")
        snippet = result.snippet.strip()
        if result.published_date:
            snippet = f"{snippet} (published: {result.published_date})".strip()
        if snippet:
            lines.append(f"    {snippet}")
        if index < len(results):
            lines.append(_OBSERVATION_SEPARATOR)
    return "\n".join(lines)
