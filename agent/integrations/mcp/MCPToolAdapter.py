"""Adapts a discovered MCP tool to the sjtuclaw ``Tool`` ABC.

Each ``MCPToolInfo`` becomes one ``MCPToolAdapter`` registered in the
``ToolRegistry``. The safety level comes from the server config (default
``shell`` - external commands are untrusted), so MCP tool calls go through the
``ApprovalManager`` unless a server explicitly downgrades to ``read_only``.
"""

from __future__ import annotations

from agent.integrations.mcp.MCPClient import MCPClient, MCPToolInfo
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolResult import ToolResult


class MCPToolAdapter(Tool):
    """A sjtuclaw Tool backed by a single MCP tool on a remote/stdio server."""

    def __init__(self, client: MCPClient, info: MCPToolInfo) -> None:
        self._client: MCPClient = client
        self._info: MCPToolInfo = info

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self._info.public_name,
            description=self._info.description,
            parameters=self._info.input_schema,
            safety_level=self._info.safety,
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        result = self._client.callTool(self._info.public_name, tool_call.arguments)
        if result.ok:
            text = result.content or "(MCP tool returned no output)"
        else:
            err = result.error or "MCP tool failed"
            text = err + (f"\n{result.content}" if result.content else "")
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name=self._info.public_name,
            result=text,
            is_error=not result.ok,
        )
