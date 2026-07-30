from __future__ import annotations

import unittest

from agent.chats.Chat import Chat
from agent.context.CompactionManager import CompactionManager
from agent.context.ContextBuilder import ContextBuilder
from agent.context.TokenEstimator import TokenEstimator
from agent.runtime.Messages import (
    AssistantMessage,
    SystemMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.tools.ToolDefinition import ToolDefinition


class _RuntimeConfig:
    context_compaction_threshold = 1024
    keep_recent_turns = 10
    compaction_target_ratio = 0.8
    max_tool_result_context_tokens = 512


class _Summarizer:
    def __init__(self) -> None:
        self.calls: list[list] = []

    def summarize(self, current: str, turns: list) -> str:
        self.calls.append(list(turns))
        return "保留用户目标和已完成进度。"


def _add(chat: Chat, *messages) -> None:
    for message in messages:
        chat.conversation.addMessage(message)


class TokenDrivenCompactionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.estimator = TokenEstimator()
        self.summarizer = _Summarizer()
        self.manager = CompactionManager(
            self.summarizer, self.estimator, _RuntimeConfig()
        )

    def test_large_recent_tool_turn_compacts_despite_keep_recent_turns(self):
        chat = Chat()
        _add(chat, UserMessage("读取 Canvas 内容"))
        for index in range(5):
            _add(
                chat,
                ToolCallMessage(
                    tool_call_id=f"call_{index}",
                    tool_name="canvas_get_assignment_detail",
                    arguments={"assignment_id": index},
                ),
                ToolResultMessage(
                    tool_call_id=f"call_{index}",
                    tool_name="canvas_get_assignment_detail",
                    result="课程资料" * 2000,
                ),
            )
        # A later active turn makes the huge tool chain an eligible completed
        # turn.  There are fewer than keep_recent_turns turns, so the old
        # message-count implementation could never compact it.
        _add(chat, UserMessage("继续"))
        context = [SystemMessage("fixed"), *chat.conversation.getMessages()]

        result = self.manager.compactIfNeeded(chat, context)

        self.assertEqual(chat.compacted_up_to, 11)
        self.assertEqual(result["compacted"], 11)
        self.assertLess(result["after_tokens"], result["before_tokens"])
        self.assertTrue(self.summarizer.calls)
        self.assertIsInstance(chat.conversation.getMessages()[10], ToolResultMessage)
        self.assertEqual(len(chat.conversation.getMessages()), 12)

    def test_never_splits_newest_tool_chain(self):
        chat = Chat()
        _add(
            chat,
            UserMessage("old"),
            AssistantMessage("old reply" * 1000),
            UserMessage("current"),
            ToolCallMessage(
                tool_call_id="call",
                tool_name="read_attachment",
                arguments={"attachment_id": "a"},
            ),
            ToolResultMessage(
                tool_call_id="call",
                tool_name="read_attachment",
                result="x" * 8000,
            ),
        )
        context = [SystemMessage("fixed"), *chat.conversation.getMessages()]

        self.manager.compactIfNeeded(chat, context)

        self.assertEqual(chat.compacted_up_to, 2)
        recent = chat.conversation.getMessages()[chat.compacted_up_to:]
        self.assertIsInstance(recent[0], UserMessage)
        self.assertIsInstance(recent[1], ToolCallMessage)
        self.assertIsInstance(recent[2], ToolResultMessage)

    def test_manual_compaction_is_not_blocked_by_short_chat(self):
        chat = Chat()
        for index in range(3):
            _add(chat, UserMessage(f"u{index}"), AssistantMessage(f"a{index}"))

        result = self.manager.compactNow(chat)

        self.assertEqual(result["compacted"], 4)
        self.assertEqual(chat.compacted_up_to, 4)
        self.assertEqual(result["recent"], 2)

    def test_tool_definitions_and_arguments_are_estimated(self):
        messages = [
            ToolCallMessage(
                tool_call_id="call",
                tool_name="write",
                arguments={"content": "中" * 1000},
            )
        ]
        base = self.estimator.estimate(messages)
        with_schema = self.estimator.estimate(
            messages,
            [ToolDefinition("write", "说明" * 500, {"type": "object"})],
        )
        self.assertGreater(base, 900)
        self.assertGreater(with_schema, base)

    def test_tool_result_context_limit_does_not_mutate_history(self):
        builder = ContextBuilder.__new__(ContextBuilder)
        builder._runtime_config = _RuntimeConfig()
        builder._token_estimator = self.estimator
        original = [
            ToolResultMessage(
                tool_call_id=f"call_{index}",
                tool_name="canvas_get_assignment_detail",
                result="中" * 3000,
            )
            for index in range(2)
        ]

        bounded = builder.boundToolResults(original)

        self.assertEqual(original[0].result, "中" * 3000)
        self.assertNotEqual(bounded[0].result, original[0].result)
        self.assertIn("full result remains in history", bounded[0].result)
        self.assertLessEqual(
            sum(self.estimator.estimateText(item.result) for item in bounded),
            _RuntimeConfig.max_tool_result_context_tokens + 4,
        )


if __name__ == "__main__":
    unittest.main()
