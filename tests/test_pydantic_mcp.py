"""Phase 6 MCPToolset construction smoke tests."""

from __future__ import annotations

import sys
from pathlib import Path
import unittest

try:
    from pydantic_ai.mcp import MCPToolset  # noqa: F401
except ImportError:  # pragma: no cover
    MCP_AVAILABLE = False
else:
    MCP_AVAILABLE = True

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.integrations.mcp.MCPConfig import MCPServerConfig  # noqa: E402
from agent.integrations.mcp.PydanticMCP import buildPydanticMcpToolsets  # noqa: E402


@unittest.skipUnless(MCP_AVAILABLE, "install pydantic-ai-slim[mcp]")
class PydanticMcpTest(unittest.TestCase):
    def test_builds_lazy_stdio_and_http_toolsets_without_connecting(self) -> None:
        toolsets = buildPydanticMcpToolsets([
            MCPServerConfig(
                id="local",
                transport="stdio",
                command="python",
                args=["-c", "print('unused')"],
            ),
            MCPServerConfig(
                id="remote",
                transport="streamable_http",
                url="https://mcp.example.invalid/mcp",
            ),
        ])
        self.assertEqual(len(toolsets), 2)
        self.assertEqual(len(toolsets), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
