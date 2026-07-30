"""MCP (Model Context Protocol) client integration.

See ``MCPConfig`` for server configuration and ``MCPClient`` for the sync
adapter around the async ``mcp`` SDK. ``MCPToolAdapter`` exposes each discovered
MCP tool as a sjtuclaw ``Tool`` for the ``ToolRegistry``.
"""

from agent.integrations.mcp.MCPConfig import MCPServerConfig, MCPConfigError, loadMCPConfig
from agent.integrations.mcp.MCPClient import MCPClient, MCPToolInfo, MCPToolResult
from agent.integrations.mcp.MCPToolAdapter import MCPToolAdapter

__all__ = [
    "MCPServerConfig",
    "MCPConfigError",
    "loadMCPConfig",
    "MCPClient",
    "MCPToolInfo",
    "MCPToolResult",
    "MCPToolAdapter",
]
