"""Tests for the MCP client integration (agent/mcp/).

Covers:
  - _sanitize + tool public-name derivation
  - loadMCPConfig (missing/enabled-filter/parse/strict errors)
  - MCPClient._runAsync bridge (no-loop and running-loop paths)
  - MCPClient.discoverTools / callTool via a mocked session (no real subprocess)
  - MCPToolAdapter (definition safety + execute -> ToolResult)

Runs with: python -m unittest tests.test_mcp_client -v
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.integrations.mcp.MCPConfig import (  # noqa: E402
    MCPConfigError, MCPServerConfig, loadMCPConfig,
)
from agent.integrations.mcp.MCPClient import MCPClient, MCPToolInfo, MCPToolResult, _sanitize  # noqa: E402
from agent.integrations.mcp.MCPToolAdapter import MCPToolAdapter  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402


class SanitizeTests(unittest.TestCase):
    def test_basic(self) -> None:
        self.assertEqual(_sanitize("filesystem"), "filesystem")
        self.assertEqual(_sanitize("my-tool!"), "my_tool")
        self.assertEqual(_sanitize("a..b"), "a_b")
        self.assertEqual(_sanitize("   "), "tool")
        self.assertEqual(_sanitize(""), "tool")


class MCPConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_mcp_")
        os.chdir(self._tmp)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _write(self, data: dict) -> None:
        Path("config").mkdir(exist_ok=True)
        Path("config/mcp.json").write_text(json.dumps(data), encoding="utf-8")

    def test_missing_returns_empty(self) -> None:
        self.assertEqual(loadMCPConfig(), [])

    def test_enabled_filter_and_parse(self) -> None:
        self._write({"servers": {
            "fs": {"enabled": True, "transport": "stdio", "command": "npx",
                   "args": ["-y", "x"], "safety": "read_only"},
            "off": {"enabled": False, "transport": "stdio", "command": "y"},
        }})
        servers = loadMCPConfig()
        self.assertEqual([s.id for s in servers], ["fs"])
        fs = servers[0]
        self.assertEqual(fs.transport, "stdio")
        self.assertEqual(fs.command, "npx")
        self.assertEqual(fs.args, ["-y", "x"])
        self.assertEqual(fs.safety, "read_only")
        self.assertTrue(fs.enabled)

    def test_http_server_parse(self) -> None:
        self._write({"servers": {
            "h": {"transport": "streamable_http", "url": "http://x/mcp",
                  "headers": {"k": "v"}, "safety": "write"},
        }})
        s = loadMCPConfig()[0]
        self.assertEqual(s.transport, "streamable_http")
        self.assertEqual(s.url, "http://x/mcp")
        self.assertEqual(s.headers, {"k": "v"})
        self.assertEqual(s.safety, "write")

    def test_invalid_transport_raises(self) -> None:
        self._write({"servers": {"x": {"transport": "ftp"}}})
        with self.assertRaises(MCPConfigError):
            loadMCPConfig()

    def test_invalid_safety_raises(self) -> None:
        self._write({"servers": {"x": {"transport": "stdio", "command": "c", "safety": "nonsense"}}})
        with self.assertRaises(MCPConfigError):
            loadMCPConfig()

    def test_malformed_json_raises(self) -> None:
        Path("config").mkdir(exist_ok=True)
        Path("config/mcp.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(MCPConfigError):
            loadMCPConfig()


class _FakeTool:
    def __init__(self, name: str, description: str = "d", schema: dict | None = None) -> None:
        self.name = name
        self.description = description
        self.inputSchema = schema or {"type": "object", "properties": {}}


class _FakeContent:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeSession:
    def __init__(self, tools: list, call_result: object | None = None) -> None:
        self._tools = tools
        self._call_result = call_result

    async def list_tools(self) -> types.SimpleNamespace:
        return types.SimpleNamespace(tools=self._tools)

    async def call_tool(self, name: str, args: dict, read_timeout_seconds=None) -> types.SimpleNamespace:
        return self._call_result


class MCPClientTests(unittest.TestCase):
    @staticmethod
    async def _trivial() -> int:
        return 42

    def test_runAsync_no_loop(self) -> None:
        self.assertEqual(MCPClient._runAsync(lambda: self._trivial()), 42)

    def test_runAsync_with_running_loop(self) -> None:
        async def outer() -> int:
            # We are inside a running loop -> _runAsync must spawn a thread.
            return MCPClient._runAsync(lambda: self._trivial())
        self.assertEqual(asyncio.run(outer()), 42)

    def _patchSession(self, client: MCPClient, session: _FakeSession) -> None:
        @asynccontextmanager
        async def _fake_open(self_: MCPClient, server: MCPServerConfig):  # noqa: ANN001
            yield session
        client._openSession = _fake_open.__get__(client, MCPClient)  # type: ignore[method-assign]

    def _server(self) -> MCPServerConfig:
        return MCPServerConfig(id="fs", transport="stdio", command="npx", safety="shell")

    def test_discover_tools_naming_and_schema(self) -> None:
        client = MCPClient([self._server()])
        self._patchSession(client, _FakeSession([
            _FakeTool("read_file", "read a file", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}),
            _FakeTool("weird name!"),
        ]))
        tools = client.discoverTools()
        names = [t.public_name for t in tools]
        self.assertIn("mcp__fs__read_file", names)
        self.assertIn("mcp__fs__weird_name", names)
        info = next(t for t in tools if t.public_name == "mcp__fs__read_file")
        self.assertEqual(info.server_id, "fs")
        self.assertEqual(info.tool_name, "read_file")
        self.assertEqual(info.safety, "shell")
        self.assertIn("path", info.input_schema["properties"])
        self.assertFalse(info.is_status)

    def test_discover_tools_failed_server_status(self) -> None:
        client = MCPClient([self._server()])

        @asynccontextmanager
        async def _bad_open(self_, server):  # noqa: ANN001
            raise RuntimeError("boom")
            yield  # pragma: no cover
        client._openSession = _bad_open.__get__(client, MCPClient)  # type: ignore[method-assign]
        tools = client.discoverTools()
        self.assertEqual(len(tools), 1)
        self.assertTrue(tools[0].is_status)
        self.assertEqual(tools[0].tool_name, "__status__")
        self.assertIn("boom", tools[0].error)

    def test_call_tool_ok_and_error(self) -> None:
        ok_result = types.SimpleNamespace(
            content=[_FakeContent("hello world")], isError=False
        )
        client = MCPClient([self._server()])
        self._patchSession(client, _FakeSession([_FakeTool("echo")], call_result=ok_result))
        client.discoverTools()
        r = client.callTool("mcp__fs__echo", {"x": 1})
        self.assertTrue(r.ok)
        self.assertIn("hello world", r.content)

        err_result = types.SimpleNamespace(content=[_FakeContent("denied")], isError=True)
        client2 = MCPClient([self._server()])
        self._patchSession(client2, _FakeSession([_FakeTool("echo")], call_result=err_result))
        client2.discoverTools()
        r2 = client2.callTool("mcp__fs__echo", {})
        self.assertFalse(r2.ok)
        self.assertIn("denied", r2.content)

    def test_call_unknown_tool(self) -> None:
        client = MCPClient([self._server()])
        self._patchSession(client, _FakeSession([]))
        client.discoverTools()
        r = client.callTool("mcp__fs__nope", {})
        self.assertFalse(r.ok)
        self.assertIn("Unknown MCP tool", r.error)


class MCPToolAdapterTests(unittest.TestCase):
    class _StubClient:
        def __init__(self, result: MCPToolResult) -> None:
            self._result = result
            self.last_args: dict | None = None

        def callTool(self, public_name: str, arguments: dict | None) -> MCPToolResult:
            self.last_args = arguments
            return self._result

    def test_definition_safety_and_name(self) -> None:
        info = MCPToolInfo(
            public_name="mcp__fs__read", server_id="fs", tool_name="read",
            description="[MCP:fs] read", input_schema={"type": "object", "properties": {}},
            safety="shell",
        )
        d = MCPToolAdapter(self._StubClient(MCPToolResult(True, "x")), info).definition
        self.assertEqual(d.name, "mcp__fs__read")
        self.assertEqual(d.safety_level, "shell")
        self.assertIn("[MCP:fs]", d.description)

    def test_execute_ok(self) -> None:
        info = MCPToolInfo("mcp__fs__read", "fs", "read", "d", {}, "read_only")
        stub = self._StubClient(MCPToolResult(True, "output text"))
        adapter = MCPToolAdapter(stub, info)
        tc = ToolCall(tool_name="mcp__fs__read", arguments={"path": "/a"})
        r = adapter.execute(tc)
        self.assertFalse(r.is_error)
        self.assertEqual(r.result, "output text")
        self.assertEqual(stub.last_args, {"path": "/a"})

    def test_execute_error(self) -> None:
        info = MCPToolInfo("mcp__fs__read", "fs", "read", "d", {}, "shell")
        stub = self._StubClient(MCPToolResult(False, "partial", "server crashed"))
        adapter = MCPToolAdapter(stub, info)
        r = adapter.execute(ToolCall(tool_name="mcp__fs__read", arguments={}))
        self.assertTrue(r.is_error)
        self.assertIn("server crashed", r.result)
        self.assertIn("partial", r.result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
