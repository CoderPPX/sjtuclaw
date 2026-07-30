"""Synchronous adapter around the async ``mcp`` client SDK.

The sjtuclaw AgentRuntime tool loop is synchronous. This module keeps MCP
integration behind a simple sync API by opening short-lived MCP sessions for
discovery and calls (one session per operation), favoring reliability over
long-lived process management. Ported from sjtu-agent's extensions/mcp_client.

Three transports are supported (stdio / sse / streamable_http). A server that
fails to start or list tools contributes a single synthetic ``__status__``
tool so the agent can report why that server is unavailable rather than the
whole registry silently dropping it.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from queue import Queue
from typing import Any

from agent.integrations.mcp.MCPConfig import MCPServerConfig

_NAME_RE = re.compile(r"[^a-zA-Z0-9_]")


def _sanitize(value: str) -> str:
    cleaned = _NAME_RE.sub("_", (value or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "tool"


@dataclass
class MCPToolInfo:
    """A discovered MCP tool (or a synthetic server-status placeholder)."""

    public_name: str           # mcp__{server}__{tool}
    server_id: str
    tool_name: str             # original name; "__status__" for synthetic
    description: str
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    safety: str = "shell"
    is_status: bool = False    # synthetic tool reporting server unavailability
    error: str = ""


@dataclass
class MCPToolResult:
    ok: bool
    content: str
    error: str = ""


class MCPClient:
    """Holds MCP server configs and exposes sync discover/call over the SDK."""

    def __init__(self, servers: list[MCPServerConfig]) -> None:
        self._servers: dict[str, MCPServerConfig] = {s.id: s for s in servers}
        # Discovered tools + a public_name -> info index. Cached until invalidated.
        self._tools: list[MCPToolInfo] = []
        self._index: dict[str, MCPToolInfo] = {}
        self._discovered: bool = False

    # ── async <-> sync bridge ──────────────────────────────────────────────
    @staticmethod
    def _runAsync(coro_factory) -> Any:
        """Run a coroutine factory to completion from sync code.

        If no event loop is running in this thread, use ``asyncio.run``. If one
        is (we were called from an async context), run the coroutine in a
        daemon thread's own loop and wait on a Queue for the result.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro_factory())

        q: Queue[tuple[bool, Any]] = Queue(maxsize=1)

        def _worker() -> None:
            try:
                q.put((True, asyncio.run(coro_factory())))
            except BaseException as exc:  # noqa: BLE001 - relay to caller
                q.put((False, exc))

        thread = threading.Thread(target=_worker, name="sjtuclaw-mcp-async", daemon=True)
        thread.start()
        ok, value = q.get()
        thread.join()
        if ok:
            return value
        raise value

    # ── session management ─────────────────────────────────────────────────
    @asynccontextmanager
    async def _openSession(self, server: MCPServerConfig):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            from mcp.client.sse import sse_client
            from mcp.client.streamable_http import streamablehttp_client
        except ImportError as exc:
            raise RuntimeError(
                "MCP client SDK is not installed (the `mcp` package)."
            ) from exc

        if server.transport == "stdio":
            if not server.command:
                raise ValueError(f"stdio MCP server '{server.id}' requires `command`.")
            params = StdioServerParameters(
                command=server.command,
                args=server.args,
                env=server.env,
                cwd=server.cwd,
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    yield session
            return

        if server.transport == "sse":
            if not server.url:
                raise ValueError(f"sse MCP server '{server.id}' requires `url`.")
            async with sse_client(
                server.url,
                headers=server.headers,
                timeout=server.timeout,
                sse_read_timeout=server.sse_read_timeout,
            ) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    yield session
            return

        if server.transport in ("streamable_http", "http"):
            if not server.url:
                raise ValueError(f"streamable_http MCP server '{server.id}' requires `url`.")
            async with streamablehttp_client(
                server.url,
                headers=server.headers,
                timeout=server.timeout,
                sse_read_timeout=server.sse_read_timeout,
            ) as (read_stream, write_stream, _get_session_id):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    yield session
            return

        raise ValueError(f"Unsupported MCP transport: {server.transport}")

    # ── discovery ──────────────────────────────────────────────────────────
    @staticmethod
    def _extractSchema(mcp_tool: Any) -> dict[str, Any]:
        schema = getattr(mcp_tool, "inputSchema", None) or getattr(mcp_tool, "input_schema", None) or {}
        if hasattr(schema, "model_dump"):
            schema = schema.model_dump(exclude_none=True)
        if not isinstance(schema, dict):
            schema = {"type": "object", "properties": {}}
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        return schema

    async def _discoverAsync(self) -> tuple[list[MCPToolInfo], dict[str, MCPToolInfo]]:
        tools: list[MCPToolInfo] = []
        index: dict[str, MCPToolInfo] = {}
        used: set[str] = set()
        for server in self._servers.values():
            try:
                async with self._openSession(server) as session:
                    result = await session.list_tools()
                tool_objs = getattr(result, "tools", []) or []
            except Exception as exc:
                public_name = self._uniqueName(
                    f"mcp__{_sanitize(server.id)}__status", used
                )
                info = MCPToolInfo(
                    public_name=public_name,
                    server_id=server.id,
                    tool_name="__status__",
                    description=f"[MCP:{server.id}] Report why this MCP server is unavailable.",
                    input_schema={"type": "object", "properties": {}},
                    safety=server.safety,
                    is_status=True,
                    error=str(exc),
                )
                tools.append(info)
                index[public_name] = info
                continue
            for idx, tool_obj in enumerate(tool_objs):
                original = getattr(tool_obj, "name", "") or f"tool_{idx}"
                public_name = self._uniqueName(
                    f"mcp__{_sanitize(server.id)}__{_sanitize(original)}", used
                )
                desc = getattr(tool_obj, "description", "") or f"MCP tool `{original}` from `{server.id}`."
                info = MCPToolInfo(
                    public_name=public_name,
                    server_id=server.id,
                    tool_name=original,
                    description=f"[MCP:{server.id}] {desc}",
                    input_schema=self._extractSchema(tool_obj),
                    safety=server.safety,
                )
                tools.append(info)
                index[public_name] = info
        return tools, index

    @staticmethod
    def _uniqueName(candidate: str, used: set[str]) -> str:
        candidate = candidate[:64]
        if candidate not in used:
            used.add(candidate)
            return candidate
        i = 2
        while True:
            suffix = f"_{i}"
            cand = candidate[: 64 - len(suffix)] + suffix
            if cand not in used:
                used.add(cand)
                return cand
            i += 1

    def discoverTools(self, force_refresh: bool = False) -> list[MCPToolInfo]:
        if not force_refresh and self._discovered:
            return list(self._tools)
        tools, index = self._runAsync(lambda: self._discoverAsync())
        self._tools, self._index, self._discovered = tools, index, True
        return list(tools)

    # ── call ───────────────────────────────────────────────────────────────
    @staticmethod
    def _contentToStr(content_item: Any) -> str:
        if hasattr(content_item, "text"):
            return str(getattr(content_item, "text"))
        if hasattr(content_item, "model_dump"):
            import json
            return json.dumps(content_item.model_dump(exclude_none=True), ensure_ascii=False)
        return str(content_item)

    async def _callAsync(self, public_name: str, arguments: dict) -> MCPToolResult:
        if not self._discovered:
            tools, index = await self._discoverAsync()
            self._tools, self._index, self._discovered = tools, index, True
        info = self._index.get(public_name)
        if info is None:
            return MCPToolResult(ok=False, content="", error=f"Unknown MCP tool: {public_name}")
        if info.is_status:
            return MCPToolResult(
                ok=False, content="",
                error=info.error or f"MCP server '{info.server_id}' unavailable",
            )
        server = self._servers.get(info.server_id)
        if server is None:
            return MCPToolResult(ok=False, content="", error=f"MCP server missing: {info.server_id}")
        async with self._openSession(server) as session:
            result = await session.call_tool(
                info.tool_name,
                arguments or {},
                read_timeout_seconds=timedelta(seconds=server.call_timeout),
            )
        parts = [self._contentToStr(item) for item in (getattr(result, "content", []) or [])]
        is_error = bool(getattr(result, "isError", False))
        return MCPToolResult(ok=not is_error, content="\n".join(p for p in parts if p), error="" if not is_error else "MCP tool reported an error")

    def callTool(self, public_name: str, arguments: dict | None = None) -> MCPToolResult:
        try:
            return self._runAsync(lambda: self._callAsync(public_name, arguments or {}))
        except Exception as exc:
            return MCPToolResult(ok=False, content="", error=str(exc))
