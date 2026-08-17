"""Production bootstrap must not import retired runtime/provider/tool bridges."""

from __future__ import annotations

import subprocess
import sys
import unittest


class ProductionWiringTest(unittest.TestCase):
    def test_runtime_import_is_pydantic_only(self) -> None:
        script = """
import sys
import app.runtime
legacy = {
    'agent.runtime.AgentRuntime',
    'agent.runtime.ChatResponse',
    'agent.providers.LLMClient',
    'agent.providers.ProviderAdapter',
    'agent.providers.OpenAIAdapter',
    'agent.providers.AnthropicAdapter',
    'agent.tools.Tool',
    'agent.tools.ToolDefinition',
    'agent.tools.ToolCall',
    'agent.tools.ToolResult',
    'agent.tools.ToolRegistry',
    'agent.tools.ToolExecutor',
    'agent.tools.WorkspaceTools',
    'agent.integrations.mcp.MCPClient',
    'agent.integrations.mcp.MCPToolAdapter',
}
print(sorted(legacy.intersection(sys.modules)))
"""
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main(verbosity=2)
