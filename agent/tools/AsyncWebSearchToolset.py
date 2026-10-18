"""Web search toolset - the ``web_search`` tool (prompts/WebSearch.md).

A plain tool: the runtime has no notion of "search"; the LLM reaches the
internet only through tool calling. The tool goes Cache -> Provider ->
Parser and returns a citable observation; provider failures come back as
structured error observations ("Search Failed" / "Authentication Failed" /
"Search Timeout") instead of exceptions, so the agent can keep answering.

The runner wires it eagerly in Chat and deferred-loading in Session; the
tool reads ``ctx.deps.web_search_client`` so the client can be hot-swapped
without rebuilding the toolset.
"""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.search.SearchParser import (
    formatErrorObservation,
    formatSearchObservation,
)
from agent.integrations.search.SearchProvider import SearchError
from agent.runtime.RunDeps import PydanticRunDeps

#: Tool-level clamp on the number of returned hits (spec: default 5).
_MAX_RESULTS_LIMIT = 10


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    client = ctx.deps.web_search_client
    if client is None:
        raise ToolFailed("web search 未配置;请在 config/search.json 填入 api_key")
    return client


def buildAsyncWebSearchToolset() -> FunctionToolset:
    """Build the web_search toolset (one tool; provider chosen by config)."""
    toolset = FunctionToolset(id="web-search-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def web_search(
        ctx: RunContext[PydanticRunDeps],
        query: str,
        max_results: int = 5,
        time_range: str | None = None,
        language: str | None = None,
    ) -> str:
        """Search the Internet for recent or external information. 联网搜索公开网页,返回可引用的标题/链接/摘要;涉及你不确定的术语、产品、人物或知识截止后的时效性信息时先搜索.

        Args:
            query: Search keywords; keep the user's original wording where possible.
            max_results: Maximum number of results to return (default 5).
            time_range: Optional recency window: day/week/month/year.
            language: Optional query language hint (providers may ignore it).
        """
        try:
            client = _client(ctx)
            results = await asyncio.to_thread(
                client.search,
                query,
                max_results=max(1, min(int(max_results), _MAX_RESULTS_LIMIT)),
                time_range=time_range,
                language=language,
            )
            return formatSearchObservation(query, results)
        except SearchError as error:
            return formatErrorObservation(error)
        except (TypeError, ValueError):
            return "Search Failed: max_results must be an integer"

    return toolset
