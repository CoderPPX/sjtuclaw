# Architecture: MCP Client Integration

## Overview

sjtuclaw can now load external **MCP (Model Context Protocol) servers** and
expose their tools as sjtuclaw `Tool`s in the `ToolRegistry`, so the agent can
call filesystem / git / browser / arbitrary third-party MCP tools through the
same `ToolExecutor` + `ApprovalManager` path as built-in tools.

This fills the largest capability gap identified in the sjtu-agent reading
report: sjtuclaw's `mcp/` directory was previously only a Skill root, with no
real MCP client.

## Module layout

```
agent/integrations/mcp/MCPConfig.py       # MCPServerConfig + loadMCPConfig (config/mcp.json)
agent/integrations/mcp/MCPClient.py       # sync adapter over the async mcp SDK: discover + call
agent/integrations/mcp/MCPToolAdapter.py  # wraps one MCP tool as a sjtuclaw Tool
config/mcp.example.json      # example server entries
app/runtime/__init__.py      # buildRuntime: discover + register MCP tools
```

`agent/integrations/mcp/` is a leaf package depending only on `agent.tools` (for the `Tool`
ABC) and `agent.integrations.mcp.MCPConfig`. It does not import the `ToolRegistry` or
`AgentRuntime` - registration is driven by `buildRuntime`.

## Config

`config/mcp.json` (optional; missing = no MCP servers, runtime starts normally):

```json
{
  "servers": {
    "filesystem": {
      "enabled": true,
      "transport": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/allowed/path"],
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

- `transport`: `stdio` | `sse` | `streamable_http`.
- `safety`: the `safety_level` applied to every tool this server contributes.
  Default `shell` - external commands are untrusted, so calls go through the
  `ApprovalManager`. A server can downgrade to `read_only` / `write`.
- `enabled: false` servers are skipped.
- A present-but-malformed file raises `MCPConfigError` (strict config discipline);
  a missing file is a normal "not configured" state.

## Sync <-> async bridge

The `mcp` SDK is async; sjtuclaw's `AgentRuntime._runLoop` is sync. `MCPClient._runAsync`
bridges this:

- **No running event loop** (the normal case from the tool loop): use `asyncio.run`.
- **Already inside a running loop**: spawn a daemon thread that runs its own
  `asyncio.run` and relay the result via a `Queue`. (Matches sjtu-agent's approach.)

Sessions are **short-lived**: each `discoverTools` / `callTool` opens a fresh
session, calls one operation, and closes it. This favors reliability over
long-lived process management and avoids known bugs with long-running MCP
subprocesses.

## Discovery

`MCPClient.discoverTools()` iterates enabled servers, opens a session, calls
`list_tools()`, and builds an `MCPToolInfo` per tool:

- `public_name = mcp__{sanitize(server.id)}__{sanitize(tool.name)}` (mirrors
  sjtu-agent's naming so MCP tools are visually distinct and never collide with
  built-ins).
- `input_schema` is extracted from the tool's `inputSchema` / `input_schema`
  (Pydantic models are `model_dump`ed).
- `safety` is the server's safety level.

A server that fails to start or list tools contributes a single synthetic
`__status__` tool (with `is_status=True`) so the agent can report *why* that
server is unavailable, rather than the server silently disappearing.

Results are cached on the `MCPClient` instance until `force_refresh`.

## Call

`MCPClient.callTool(public_name, arguments)` looks up the cached `MCPToolInfo`,
opens a short session, calls `session.call_tool(tool_name, arguments,
read_timeout_seconds=...)`, and aggregates `content` items into a string. The
MCP `isError` flag maps to `MCPToolResult.ok = False`.

## Tool adapter

`MCPToolAdapter(client, info)` implements the `Tool` ABC:

- `definition` -> `ToolDefinition(name=public_name, description, parameters,
  safety_level=info.safety)`.
- `execute(tool_call)` -> `client.callTool(...)` -> `ToolResult(result, is_error)`.

Because `safety_level` defaults to `shell`, MCP tool calls go through the
`ApprovalManager` (the same gate as `run_command`), unless a server overrides
`safety`.

## Wiring

`buildRuntime()` (after the Shuiyuan block):

```python
_mcp_servers = loadMCPConfig()
if _mcp_servers:
    _mcp_client = MCPClient(_mcp_servers)
    _mcp_tools = _mcp_client.discoverTools()
    for _mcp_info in _mcp_tools:
        _tool_registry.register(MCPToolAdapter(_mcp_client, _mcp_info))
```

MCP tools are **Session-only**: they are not added to
`CHAT_ALLOWED_TOOL_NAMES`, so the Chat domain (pet / Feishu) cannot invoke
external MCP tools. This is a safe default; the whitelist can be relaxed later.

## Naming collision note

sjtuclaw has a top-level `mcp/` directory that is a **Skill root** (scanned by
`SkillLoader`). The MCP *client* code lives in `agent/integrations/mcp/` and its config in
`config/mcp.json` - separate from the Skill root `mcp/`. The two share a name
but are distinct paths; no conflict.

## What is NOT included

- **MCP server**: sjtuclaw does not yet expose its own tools as an MCP server
  (sjtu-agent has a FastMCP server; not ported here). Client-only this phase.
- **Live tool refresh**: discovery runs once at `buildRuntime`. A config change
  needs a restart (or a future `reloadMCP()` analogous to `reloadModels`).
