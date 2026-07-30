# API Reference: MCP Client

Public surface for the MCP client integration (`agent/integrations/mcp/`).

## `agent.integrations.mcp.MCPConfig`

### `MCPServerConfig` (dataclass)
```python
@dataclass
class MCPServerConfig:
    id: str
    enabled: bool = True
    transport: str = "stdio"          # "stdio" | "sse" | "streamable_http"
    command: str = ""                 # stdio only
    args: list[str] = field(default_factory=list)
    env: dict[str, str] | None = None # stdio only
    cwd: str | None = None            # stdio only
    url: str = ""                     # sse / streamable_http
    headers: dict[str, str] | None = None
    timeout: float = 10.0             # connect/init seconds
    call_timeout: float = 120.0       # per-call seconds
    sse_read_timeout: float = 300.0
    safety: str = "shell"             # safety_level for this server's tools
```

### `loadMCPConfig() -> list[MCPServerConfig]`
Read `config/mcp.json` (`{"servers": {id: {...}, ...}}`). Returns `[]` if the
file is absent. Only `enabled: true` servers are returned. A present-but-malformed
file raises `MCPConfigError`.

### `MCPConfigError(Exception)`

## `agent.integrations.mcp.MCPClient`

### `MCPToolInfo` (dataclass)
```python
@dataclass
class MCPToolInfo:
    public_name: str          # mcp__{server}__{tool}
    server_id: str
    tool_name: str            # original name; "__status__" for synthetic
    description: str
    input_schema: dict[str, Any] = {"type":"object","properties":{}}
    safety: str = "shell"
    is_status: bool = False   # synthetic tool reporting server unavailability
    error: str = ""
```

### `MCPToolResult` (dataclass)
```python
@dataclass
class MCPToolResult:
    ok: bool
    content: str
    error: str = ""
```

### `MCPClient(servers: list[MCPServerConfig])`
```python
def discoverTools(self, force_refresh: bool = False) -> list[MCPToolInfo]
def callTool(self, public_name: str, arguments: dict | None = None) -> MCPToolResult
```
- `discoverTools`: opens a short session per enabled server, calls `list_tools()`,
  builds `MCPToolInfo` with `public_name = mcp__{sanitize(id)}__{sanitize(name)}`.
  A failed server yields one synthetic `__status__` tool. Cached on the instance.
- `callTool`: opens a short session, calls the MCP tool, aggregates content. Maps
  MCP `isError` -> `ok=False`. Unknown tool / missing server -> `ok=False` with
  `error`. Any exception is caught -> `MCPToolResult(ok=False, error=str(exc))`.

### `_sanitize(value: str) -> str`
Replaces non-`[a-zA-Z0-9_]` with `_`, collapses runs, strips; empty -> `"tool"`.

## `agent.integrations.mcp.MCPToolAdapter`

### `MCPToolAdapter(client: MCPClient, info: MCPToolInfo)` implements `Tool`
```python
@property
def definition(self) -> ToolDefinition
# -> ToolDefinition(name=info.public_name, description=info.description,
#                   parameters=info.input_schema, safety_level=info.safety)

def execute(self, tool_call: ToolCall) -> ToolResult
# -> client.callTool(info.public_name, tool_call.arguments)
#    ok -> ToolResult(result=content); not ok -> ToolResult(result=error+content, is_error=True)
```

## `app.runtime` (runtime bridge)

`buildRuntime()` loads MCP servers and registers adapters:
```python
_mcp_servers = loadMCPConfig()
if _mcp_servers:
    _mcp_client = MCPClient(_mcp_servers)
    for _info in _mcp_client.discoverTools():
        _tool_registry.register(MCPToolAdapter(_mcp_client, _info))
```
MCP tools are Session-only (not in `CHAT_ALLOWED_TOOL_NAMES`).

## Config file

`config/mcp.json` (optional):
```json
{
  "servers": {
    "<id>": {
      "enabled": true,
      "transport": "stdio",
      "command": "...", "args": [...], "env": {...},
      "safety": "shell"
    },
    "<id2>": {
      "enabled": true,
      "transport": "streamable_http",
      "url": "http://.../mcp",
      "safety": "read_only"
    }
  }
}
```
