from __future__ import annotations

import json

from agent.integrations.web.WebClient import PublicWebClient, WebResearchError
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, ToolDefinition
from agent.tools.ToolResult import ToolResult


def _result(call: ToolCall, name: str, value: object, error: bool = False) -> ToolResult:
    return ToolResult(call.toolCallId, name, json.dumps(value, ensure_ascii=False, indent=2) if not isinstance(value, str) else value, error)


class SearchWebTool(Tool):
    def __init__(self, client: PublicWebClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="search_web",
            description="Search the public web for current sources. Returns titles, snippets, and URLs; does not log in or submit forms.",
            parameters={"type":"object", "properties":{"query":{"type":"string"}, "limit":{"type":"integer"}}, "required":["query"]},
            safety_level=SAFETY_READ_ONLY,
            capabilities={"web.read"}, contexts={"session", "chat"}, integration="web",
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            return _result(tool_call, "search_web", self._client.search(str(tool_call.arguments.get("query") or ""), tool_call.arguments.get("limit", 6)))
        except (WebResearchError, ValueError) as exc:
            return _result(tool_call, "search_web", str(exc), True)


class ReadWebPageTool(Tool):
    def __init__(self, client: PublicWebClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_webpage",
            description="Read the main text of a public HTML page. Use after search_web when a source needs verification. Private/local URLs, logins, and form actions are not supported.",
            parameters={"type":"object", "properties":{"url":{"type":"string"}, "max_chars":{"type":"integer"}}, "required":["url"]},
            safety_level=SAFETY_READ_ONLY,
            capabilities={"web.read"}, contexts={"session", "chat"}, integration="web",
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            return _result(tool_call, "read_webpage", self._client.readPage(str(tool_call.arguments.get("url") or ""), tool_call.arguments.get("max_chars", 12000)))
        except (WebResearchError, ValueError) as exc:
            return _result(tool_call, "read_webpage", str(exc), True)
