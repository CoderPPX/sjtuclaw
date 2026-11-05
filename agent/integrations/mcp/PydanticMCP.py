"""PydanticAI MCPToolset construction from the existing config model."""

from __future__ import annotations

from typing import Any

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.mcp import MCPToolset
from fastmcp.client.transports import (
    SSETransport,
    StdioTransport,
    StreamableHttpTransport,
)

from agent.integrations.mcp.MCPConfig import MCPServerConfig
from agent.runtime.RunDeps import approvalMode


def buildPydanticMcpToolsets(
    servers: list[MCPServerConfig],
) -> list[Any]:
    """Build lazy PydanticAI toolsets; connections open only during a run."""
    result: list[MCPToolset] = []
    for server in servers:
        if server.transport == "stdio":
            if not server.command:
                continue
            client = StdioTransport(
                command=server.command,
                args=server.args,
                env=server.env,
                cwd=server.cwd,
            )
        elif server.transport == "sse":
            if not server.url:
                continue
            client = SSETransport(
                server.url,
                headers=server.headers,
                sse_read_timeout=server.sse_read_timeout,
            )
        elif server.transport in {"http", "streamable_http"}:
            if not server.url:
                continue
            client = StreamableHttpTransport(
                server.url,
                headers=server.headers,
            )
        else:
            continue

        async def process_tool_call(
            ctx: RunContext,
            call_tool,
            name: str,
            arguments: dict[str, Any],
            _safety=server.safety,
            _prefix=f"mcp__{server.id}",
        ):
            policy = getattr(ctx.deps, "permission_policy", None)
            if policy is not None:
                decision = policy.decide(
                    f"{_prefix}_{name}",
                    arguments,
                    _safety,
                    mode=approvalMode(ctx.deps),
                )
                if decision.action == "deny":
                    raise ToolFailed(decision.reason)
                if decision.action == "approval" and not ctx.tool_call_approved:
                    raise ApprovalRequired(metadata={"reason": decision.reason})
            return await call_tool(name, arguments)

        toolset = MCPToolset(
                client,
                id=f"mcp:{server.id}",
                init_timeout=server.timeout,
                read_timeout=server.call_timeout,
                process_tool_call=process_tool_call,
            )
        result.append(toolset.prefixed(f"mcp__{server.id}"))
    return result
