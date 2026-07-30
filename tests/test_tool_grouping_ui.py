import unittest

from agent.runtime.Messages import ToolCallMessage, ToolResultMessage
from app.cli.widgets import ToolChainBlock
from gateway.SessionRouter import serializeMessage


class ToolGroupingUiTest(unittest.TestCase):
    def test_session_serializer_preserves_tool_call_ids(self) -> None:
        call = ToolCallMessage(
            tool_call_id="call_1",
            tool_name="read_file",
            arguments={"path": "README.md"},
        )
        result = ToolResultMessage(
            tool_call_id="call_1",
            tool_name="read_file",
            result="ok",
            is_error=False,
        )

        self.assertEqual(serializeMessage(call)["tool_call_id"], "call_1")
        self.assertEqual(serializeMessage(result)["tool_call_id"], "call_1")

    def test_cli_tool_chain_uses_compact_title_and_stays_collapsed_on_error(self) -> None:
        chain = ToolChainBlock()

        chain.append_call("read_file", {"path": "README.md"})
        chain.append_result("read_file", "ok", False)
        chain.append_call("run_command", {"command": "false"})
        chain.append_result("run_command", "failed", True)

        self.assertEqual(chain.title, "Called 2 tools")
        self.assertTrue(chain.collapsed)

    def test_cli_tool_chain_can_start_expanded(self) -> None:
        chain = ToolChainBlock(collapsed=False)

        chain.append_call("read_file", {"path": "README.md"})

        self.assertEqual(chain.title, "Called 1 tool")
        self.assertFalse(chain.collapsed)


if __name__ == "__main__":
    unittest.main()
