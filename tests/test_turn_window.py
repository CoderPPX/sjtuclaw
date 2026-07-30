from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.context.TurnWindow import (  # noqa: E402
    conversationTurnSpans,
    recentTurnStart,
    safeRecentStart,
)
from agent.runtime.Messages import (  # noqa: E402
    AssistantMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.sessions.Session import Session  # noqa: E402


def _tool_call(i: int) -> ToolCallMessage:
    return ToolCallMessage(
        tool_call_id=f"call_{i}",
        tool_name="read_file",
        arguments={"path": f"f{i}.txt"},
    )


def _tool_result(i: int) -> ToolResultMessage:
    return ToolResultMessage(
        tool_call_id=f"call_{i}",
        tool_name="read_file",
        result=f"result {i}",
    )


class TurnWindowTest(unittest.TestCase):
    def test_safe_recent_start_backs_up_to_user_boundary(self):
        messages = [
            UserMessage("old"),
            AssistantMessage("old reply"),
            UserMessage("continue"),
            *[_tool_call(i) for i in range(5)],
            *[_tool_result(i) for i in range(5)],
            *[_tool_call(i) for i in range(5, 10)],
            *[_tool_result(i) for i in range(5, 10)],
        ]

        naive_start = len(messages) - 8
        self.assertNotIsInstance(messages[naive_start], UserMessage)
        self.assertEqual(safeRecentStart(messages, 8), 2)

    def test_context_builder_keeps_all_uncompacted_turns(self):
        rc = RuntimeConfig()
        rc._keep_recent_turns = 4  # naive recent_msg_count = 8
        session = Session(workspace_path="/tmp")
        for msg in [
            UserMessage("old"),
            AssistantMessage("old reply"),
            UserMessage("continue"),
            *[_tool_call(i) for i in range(5)],
            *[_tool_result(i) for i in range(5)],
            *[_tool_call(i) for i in range(5, 10)],
            *[_tool_result(i) for i in range(5, 10)],
        ]:
            session.conversation.addMessage(msg)

        built = ContextBuilder(rc).build(session)
        conversation = [
            m for m in built
            if isinstance(m, (UserMessage, AssistantMessage, ToolCallMessage, ToolResultMessage))
        ]
        self.assertIsInstance(conversation[0], UserMessage)
        self.assertEqual(conversation[0].content, "old")
        self.assertEqual(len(conversation), len(session.conversation.getMessages()))

    def test_turn_spans_count_tool_chain_as_one_turn(self):
        messages = [
            UserMessage("old"),
            *[_tool_call(i) for i in range(5)],
            *[_tool_result(i) for i in range(5)],
            UserMessage("new"),
            AssistantMessage("reply"),
        ]
        spans = conversationTurnSpans(messages)
        self.assertEqual([(span.start, span.end) for span in spans], [(0, 11), (11, 13)])
        self.assertEqual(recentTurnStart(messages, 1), 11)


if __name__ == "__main__":
    unittest.main()
