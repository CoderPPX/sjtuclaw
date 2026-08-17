# API Reference: PydanticAI MCP toolsets

MCP is exposed through the official PydanticAI `MCPToolset`; sjtuclaw does not
maintain a synchronous MCP client or a per-tool adapter.

## `agent.integrations.mcp.MCPConfig`

`MCPServerConfig` and `loadMCPConfig()` describe optional stdio, SSE, and
streamable HTTP servers. A missing `config/mcp.json` returns an empty list;
malformed configuration raises `MCPConfigError`.

## `buildPydanticMcpToolsets`

```python
from agent.integrations.mcp.PydanticMCP import buildPydanticMcpToolsets

toolsets = buildPydanticMcpToolsets(loadMCPConfig())
```

The function creates lazy PydanticAI `MCPToolset` instances. Connections are
opened and closed by PydanticAI during the Agent run. Tool names are prefixed
with the server id to avoid collisions, and the configured safety policy is
applied through the tool-call hook.

The returned toolsets are attached to `PydanticConversationRunner` for Session
runs only. They are not exposed as frontend objects or enabled for Chat.

## Config example

```json
{
  "servers": {
    "local": {
      "enabled": true,
      "transport": "stdio",
      "command": "python",
      "args": ["mcp_server.py"],
      "safety": "shell"
    },
    "remote": {
      "enabled": true,
      "transport": "streamable_http",
      "url": "http://127.0.0.1:8000/mcp",
      "safety": "read_only"
    }
  }
}
```
