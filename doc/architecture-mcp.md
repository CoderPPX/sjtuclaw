# Architecture: PydanticAI MCP integration

MCP is an integration toolset owned by PydanticAI. The backend keeps only the
configuration loader and the product permission boundary:

```text
config/mcp.json
      │
      ▼
MCPServerConfig -> MCPToolset (PydanticAI, lazy connection)
      │
      ▼
PydanticConversationRunner -> PermissionPolicy -> InteractionBroker
```

`agent/integrations/mcp/PydanticMCP.py` supports stdio, SSE, and streamable
HTTP transports through the official PydanticAI MCP integration. There is no
project-owned sync/async bridge, tool discovery cache, or MCP adapter class.

MCP toolsets are attached only to Session runs. Chat, Pet, and Feishu cannot
invoke external MCP tools by default. Server safety defaults to `shell`, so
untrusted external operations reach the normal approval boundary.

The example configuration uses a Python command; the backend does not require
Node.js. Frontend development may still use the existing React build tooling.
