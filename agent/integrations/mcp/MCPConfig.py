"""MCP server configuration - config/mcp.json.

Optional config: when absent, no MCP servers are loaded (the runtime starts
normally, like Shuiyuan without an API key). Each server describes a transport
(stdio / sse / streamable_http) and a per-server safety override for the tools
it contributes (default ``shell`` - external commands are untrusted, so MCP
tool calls go through the ApprovalManager unless explicitly downgraded).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

MCP_CONFIG_PATH = Path("config/mcp.json")

# Valid safety levels for MCP tools (mirror agent.tools.ToolDefinition).
_VALID_SAFETY = ("read_only", "write", "shell")
_VALID_TRANSPORTS = ("stdio", "sse", "streamable_http")


class MCPConfigError(Exception):
    """Raised when config/mcp.json is present but malformed."""


@dataclass
class MCPServerConfig:
    """One MCP server entry."""

    id: str
    enabled: bool = True
    transport: str = "stdio"          # stdio | sse | streamable_http
    command: str = ""                 # stdio only
    args: list[str] = field(default_factory=list)        # stdio only
    env: dict[str, str] | None = None                     # stdio only
    cwd: str | None = None                                # stdio only
    url: str = ""                       # sse / streamable_http
    headers: dict[str, str] | None = None                 # sse / streamable_http
    timeout: float = 10.0              # connect/init seconds
    call_timeout: float = 120.0        # per-call seconds
    sse_read_timeout: float = 300.0    # sse / streamable_http read timeout
    safety: str = "shell"             # safety_level for this server's tools


def _parseServer(server_id: str, raw: dict) -> MCPServerConfig:
    transport = str(raw.get("transport", "stdio")).lower()
    if transport not in _VALID_TRANSPORTS:
        raise MCPConfigError(
            f"MCP server '{server_id}': invalid transport '{transport}' "
            f"(must be one of {_VALID_TRANSPORTS})"
        )
    safety = str(raw.get("safety", "shell")).lower()
    if safety not in _VALID_SAFETY:
        raise MCPConfigError(
            f"MCP server '{server_id}': invalid safety '{safety}' "
            f"(must be one of {_VALID_SAFETY})"
        )
    env = raw.get("env")
    headers = raw.get("headers")
    return MCPServerConfig(
        id=server_id,
        enabled=bool(raw.get("enabled", True)),
        transport=transport,
        command=str(raw.get("command", "")),
        args=[str(x) for x in raw.get("args", [])],
        env=dict(env) if isinstance(env, dict) else None,
        cwd=str(raw.get("cwd")) or None,
        url=str(raw.get("url", "")),
        headers=dict(headers) if isinstance(headers, dict) else None,
        timeout=float(raw.get("timeout", 10)),
        call_timeout=float(raw.get("call_timeout", 120)),
        sse_read_timeout=float(raw.get("sse_read_timeout", 300)),
        safety=safety,
    )


def loadMCPConfig() -> list[MCPServerConfig]:
    """Load config/mcp.json. Returns [] if the file is absent.

    Only enabled servers are returned. A present-but-malformed file raises
    ``MCPConfigError`` (strict, per project config discipline); a missing file
    is a normal "not configured" state and returns [].
    """
    if not MCP_CONFIG_PATH.is_file():
        return []
    try:
        raw = json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise MCPConfigError(f"{MCP_CONFIG_PATH} is not valid JSON: {e}")
    if not isinstance(raw, dict):
        raise MCPConfigError(f"{MCP_CONFIG_PATH} must be a JSON object")
    servers = raw.get("servers", {})
    if not isinstance(servers, dict):
        raise MCPConfigError(f"{MCP_CONFIG_PATH} 'servers' must be an object")
    parsed: list[MCPServerConfig] = []
    for server_id, server_cfg in servers.items():
        if not isinstance(server_cfg, dict):
            raise MCPConfigError(f"MCP server '{server_id}' must be an object")
        cfg = _parseServer(str(server_id), server_cfg)
        if cfg.enabled:
            parsed.append(cfg)
    return parsed
