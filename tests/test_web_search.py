"""Tests for the web_search integration (prompts/WebSearch.md).

Covers:
  - SearchConfig: missing -> defaults (disabled); malformed -> SearchConfigError
  - provider factory: tavily -> TavilyClient; unknown -> SearchError
  - TavilyClient via httpx.MockTransport: success parse, 401 -> invalid_token,
    timeout, 500 -> http_error, non-JSON, max_results clamp, 10-min cache
  - SearchParser: numbered citable observation; empty results; error headlines
  - toolset: success/error observations, unconfigured deps -> ToolFailed
  - Chat exposure: web_search metadata allows the Chat profile

Runs with: python -m unittest tests.test_web_search -v
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from agent.integrations.search.SearchCache import SearchCache  # noqa: E402
from agent.integrations.search.SearchConfig import (  # noqa: E402
    SearchConfig,
    SearchConfigError,
    loadSearchConfig,
)
from agent.integrations.search.SearchFactory import createSearchProvider  # noqa: E402
from agent.integrations.search.SearchParser import (  # noqa: E402
    formatErrorObservation,
    formatSearchObservation,
)
from agent.integrations.search.SearchProvider import (  # noqa: E402
    SearchError,
    SearchResult,
)
from agent.integrations.search.BraveClient import BraveClient  # noqa: E402
from agent.integrations.search.TavilyClient import TavilyClient  # noqa: E402
from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402

_TAVILY_OK = {
    "query": "llama.cpp release",
    "results": [
        {
            "title": "llama.cpp releases",
            "url": "https://github.com/ggml-org/llama.cpp",
            "content": "Latest release notes for llama.cpp.",
            "score": 0.98,
        },
        {
            "title": "llama.cpp README",
            "url": "https://github.com/ggml-org/llama.cpp/blob/master/README.md",
            "content": "LLM inference in C/C++.",
        },
    ],
}


def _tavilyTransport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _client(transport: httpx.MockTransport, **kwargs) -> TavilyClient:
    defaults = dict(api_key="tvly-test", timeout=5.0)
    defaults.update(kwargs)
    return TavilyClient(transport=transport, **defaults)


def _configModule():
    """The package __init__ re-exports the SearchConfig dataclass, shadowing
    the submodule attribute on the package; resolve the real module instead."""
    return importlib.import_module("agent.integrations.search.SearchConfig")


class SearchConfigTests(unittest.TestCase):
    def test_missing_file_returns_disabled_defaults(self) -> None:
        cfg_module = _configModule()

        with mock.patch.object(cfg_module, "SEARCH_CONFIG_PATH", Path("/nonexistent/search.json")):
            config = loadSearchConfig()
        self.assertFalse(config.hasKey)
        self.assertEqual(config.provider, "tavily")
        self.assertEqual(config.base_url, "")
        self.assertEqual(config.max_results, 5)

    def test_valid_file_loads(self) -> None:
        cfg_module = _configModule()

        payload = {
            "provider": "tavily",
            "base_url": "https://api.tavily.com/",
            "api_key": "tvly-abc",
            "timeout": 9,
            "max_results": 7,
        }
        with mock.patch.object(
            cfg_module, "SEARCH_CONFIG_PATH",
            mock.Mock(is_file=mock.Mock(return_value=True),
                      read_text=mock.Mock(return_value=json.dumps(payload))),
        ):
            config = loadSearchConfig()
        self.assertTrue(config.hasKey)
        self.assertEqual(config.base_url, "https://api.tavily.com")
        self.assertEqual(config.timeout, 9.0)
        self.assertEqual(config.max_results, 7)

    def test_malformed_json_raises(self) -> None:
        cfg_module = _configModule()

        with mock.patch.object(
            cfg_module, "SEARCH_CONFIG_PATH",
            mock.Mock(is_file=mock.Mock(return_value=True),
                      read_text=mock.Mock(return_value="{oops")),
        ):
            with self.assertRaises(SearchConfigError):
                loadSearchConfig()

    def test_non_object_raises(self) -> None:
        cfg_module = _configModule()

        with mock.patch.object(
            cfg_module, "SEARCH_CONFIG_PATH",
            mock.Mock(is_file=mock.Mock(return_value=True),
                      read_text=mock.Mock(return_value="[]")),
        ):
            with self.assertRaises(SearchConfigError):
                loadSearchConfig()

    def test_bad_timeout_raises(self) -> None:
        cfg_module = _configModule()

        payload = json.dumps({"api_key": "tvly-x", "timeout": -1})
        with mock.patch.object(
            cfg_module, "SEARCH_CONFIG_PATH",
            mock.Mock(is_file=mock.Mock(return_value=True), read_text=mock.Mock(return_value=payload)),
        ):
            with self.assertRaises(SearchConfigError):
                loadSearchConfig()

    def test_your_prefix_key_is_not_configured(self) -> None:
        config = SearchConfig(api_key="YOUR_TAVILY_KEY")
        self.assertFalse(config.hasKey)


class SearchFactoryTests(unittest.TestCase):
    def test_tavily_builds_tavily_client(self) -> None:
        provider = createSearchProvider(SearchConfig(api_key="tvly-x"))
        self.assertIsInstance(provider, TavilyClient)

    def test_brave_builds_brave_client(self) -> None:
        provider = createSearchProvider(SearchConfig(provider="brave", api_key="bsa-x"))
        self.assertIsInstance(provider, BraveClient)

    def test_unknown_provider_raises(self) -> None:
        with self.assertRaises(SearchError):
            createSearchProvider(SearchConfig(provider="serper", api_key="x"))


class TavilyClientTests(unittest.TestCase):
    def test_search_parses_results(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_TAVILY_OK)

        client = _client(_tavilyTransport(handler))
        results = client.search("llama.cpp release")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].title, "llama.cpp releases")
        self.assertEqual(results[0].url, "https://github.com/ggml-org/llama.cpp")
        self.assertIn("release notes", results[0].snippet)
        self.assertEqual(seen[0].headers.get("Authorization"), "Bearer tvly-test")
        body = json.loads(seen[0].content)
        self.assertEqual(body["query"], "llama.cpp release")
        self.assertEqual(body["max_results"], 5)
        self.assertNotIn("time_range", body)
        self.assertNotIn("language", body)

    def test_time_range_forwarded_and_invalid_rejected(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"results": []})

        client = _client(_tavilyTransport(handler))
        client.search("news", time_range="week", max_results=3)
        body = json.loads(seen[0].content)
        self.assertEqual(body["time_range"], "week")
        self.assertEqual(body["max_results"], 3)
        with self.assertRaises(SearchError) as raised:
            client.search("news", time_range="fortnight")
        self.assertEqual(raised.exception.code, "invalid_param")

    def test_empty_query_rejected(self) -> None:
        client = _client(_tavilyTransport(lambda request: httpx.Response(200, json={})))
        with self.assertRaises(SearchError) as raised:
            client.search("   ")
        self.assertEqual(raised.exception.code, "invalid_param")

    def test_auth_failure_maps_to_invalid_token(self) -> None:
        client = _client(_tavilyTransport(
            lambda request: httpx.Response(401, json={"detail": "bad key"})
        ))
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "invalid_token")

    def test_server_error_maps_to_http_error(self) -> None:
        client = _client(_tavilyTransport(
            lambda request: httpx.Response(500, text="boom")
        ))
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "http_error")

    def test_timeout_maps_to_timeout(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("too slow", request=request)

        client = _client(_tavilyTransport(handler))
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "timeout")

    def test_cache_hits_within_ttl(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(200, json=_TAVILY_OK)

        client = _client(_tavilyTransport(handler))
        first = client.search("llama.cpp release")
        second = client.search("llama.cpp release")
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)
        # A different query or different max_results misses the cache.
        client.search("llama.cpp release", max_results=3)
        client.search("other query")
        self.assertEqual(len(calls), 3)

    def test_expired_cache_entry_misses(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(200, json=_TAVILY_OK)

        cache = SearchCache(ttl_seconds=0.01)
        client = _client(_tavilyTransport(handler), cache=cache)
        client.search("q")
        import time as _time

        _time.sleep(0.03)
        client.search("q")
        self.assertEqual(len(calls), 2)


class BraveClientTests(unittest.TestCase):
    _BRAVE_OK = {
        "type": "search",
        "web": {
            "results": [
                {
                    "title": "PydanticAI <strong>docs</strong>",
                    "url": "https://ai.pydantic.dev",
                    "description": "Agent framework <strong>with</strong> typed tools.",
                    "age": "2 days ago",
                },
                {"title": "  ", "url": "https://skipped.example", "description": "no title"},
            ],
        },
    }

    def _client(self, handler, **kwargs) -> BraveClient:
        defaults = dict(api_key="bsa-test", timeout=5.0)
        defaults.update(kwargs)
        return BraveClient(transport=httpx.MockTransport(handler), **defaults)

    def test_search_parses_results_and_strips_markup(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=self._BRAVE_OK)

        client = self._client(handler)
        results = client.search("pydantic ai")
        self.assertEqual(len(results), 1)  # blank-title entry skipped
        self.assertEqual(results[0].title, "PydanticAI docs")
        self.assertIn("Agent framework with typed tools.", results[0].snippet)
        self.assertEqual(results[0].published_date, "2 days ago")
        self.assertEqual(seen[0].headers.get("X-Subscription-Token"), "bsa-test")
        self.assertEqual(seen[0].url.params["q"], "pydantic ai")
        self.assertEqual(seen[0].url.params["count"], "5")
        self.assertNotIn("freshness", seen[0].url.params)

    def test_time_range_and_language_forwarded(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"web": {"results": []}})

        client = self._client(handler)
        client.search("news", time_range="week", max_results=3, language="zh")
        params = seen[0].url.params
        self.assertEqual(params["freshness"], "pw")
        self.assertEqual(params["count"], "3")
        self.assertEqual(params["search_lang"], "zh")
        with self.assertRaises(SearchError) as raised:
            client.search("news", time_range="fortnight")
        self.assertEqual(raised.exception.code, "invalid_param")

    def test_auth_failure_maps_to_invalid_token(self) -> None:
        client = self._client(
            lambda request: httpx.Response(401, json={"error": "bad token"})
        )
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "invalid_token")

    def test_rate_limit_maps_to_http_error(self) -> None:
        client = self._client(lambda request: httpx.Response(429, text="slow down"))
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "http_error")
        self.assertIn("rate limit", str(raised.exception))

    def test_timeout_maps_to_timeout(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("too slow", request=request)

        client = self._client(handler)
        with self.assertRaises(SearchError) as raised:
            client.search("q")
        self.assertEqual(raised.exception.code, "timeout")

    def test_cache_hits_within_ttl(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(200, json=self._BRAVE_OK)

        client = self._client(handler)
        first = client.search("pydantic ai")
        second = client.search("pydantic ai")
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)


class SearchParserTests(unittest.TestCase):
    def test_format_includes_citations_title_url_summary(self) -> None:
        results = [
            SearchResult(title="Title One", url="https://a.example/1", snippet="Summary one."),
            SearchResult(title="Title Two", url="https://a.example/2", snippet="Summary two."),
        ]
        text = formatSearchObservation("test query", results)
        self.assertIn('[1] Title One', text)
        self.assertIn('URL: https://a.example/1', text)
        self.assertIn('[2] Title Two', text)
        self.assertIn('Summary two.', text)
        self.assertIn('test query', text)
        # Citation order: [1] must appear before [2].
        self.assertLess(text.index('[1]'), text.index('[2]'))

    def test_format_empty_results(self) -> None:
        text = formatSearchObservation("q", [])
        self.assertIn('0 results', text)
        self.assertIn('No results found', text)

    def test_error_headlines(self) -> None:
        self.assertTrue(formatErrorObservation(
            SearchError("invalid_token", "bad key")).startswith("Authentication Failed"))
        self.assertTrue(formatErrorObservation(
            SearchError("timeout", "slow")).startswith("Search Timeout"))
        self.assertTrue(formatErrorObservation(
            SearchError("http_error", "boom")).startswith("Search Failed"))


class WebSearchToolsetTests(unittest.IsolatedAsyncioTestCase):
    def _toolset(self):
        from agent.tools.AsyncWebSearchToolset import buildAsyncWebSearchToolset

        return buildAsyncWebSearchToolset()

    def _ctx(self, client) -> SimpleNamespace:
        return SimpleNamespace(deps=PydanticRunDeps(
            owner_id="t", owner_type="chat", owner=None, web_search_client=client,
        ))

    def test_tool_name_and_description(self) -> None:
        toolset = self._toolset()
        self.assertIn("web_search", toolset.tools)
        description = toolset.tools["web_search"].description or ""
        self.assertTrue(
            description.startswith("Search the Internet for recent or external information."),
            description,
        )

    async def test_success_returns_citable_observation(self) -> None:
        client = _client(_tavilyTransport(lambda request: httpx.Response(200, json=_TAVILY_OK)))
        fn = self._toolset().tools["web_search"].function
        text = await fn(self._ctx(client), "llama.cpp release")
        self.assertIn("[1] llama.cpp releases", text)
        self.assertIn("https://github.com/ggml-org/llama.cpp", text)

    async def test_error_returns_observation_not_exception(self) -> None:
        client = _client(_tavilyTransport(
            lambda request: httpx.Response(401, json={"detail": "bad key"})
        ))
        fn = self._toolset().tools["web_search"].function
        text = await fn(self._ctx(client), "q")
        self.assertTrue(text.startswith("Authentication Failed"))

    async def test_timeout_returns_timeout_observation(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("too slow", request=request)

        client = _client(_tavilyTransport(handler))
        fn = self._toolset().tools["web_search"].function
        text = await fn(self._ctx(client), "q")
        self.assertTrue(text.startswith("Search Timeout"))

    async def test_unconfigured_deps_raise_with_hint(self) -> None:
        from pydantic_ai import ToolFailed

        fn = self._toolset().tools["web_search"].function
        with self.assertRaises(ToolFailed) as raised:
            await fn(self._ctx(None), "q")
        self.assertIn("config/search.json", str(raised.exception))


class ChatExposureTests(unittest.TestCase):
    def test_web_search_in_chat_profile(self) -> None:
        from agent.runtime.ToolProfiles import CHAT_PROFILE, exposedToolNames
        from agent.tools.AsyncWebSearchToolset import buildAsyncWebSearchToolset

        self.assertIn("web_search", exposedToolNames(buildAsyncWebSearchToolset(), CHAT_PROFILE))


if __name__ == "__main__":
    unittest.main()
