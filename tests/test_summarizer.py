from __future__ import annotations

import unittest

from agent.context.Summarizer import Summarizer
from agent.providers.LLMClient import LLMError
from agent.runtime.ChatResponse import StreamDelta
from agent.runtime.Messages import (
    AssistantMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)


class _StreamingClient:
    def __init__(self, deltas: list[StreamDelta] | None = None) -> None:
        self.deltas = deltas or [
            StreamDelta(type="text", text="摘要"),
            StreamDelta(type="text", text="完成"),
            StreamDelta(type="done", stop_reason="end_turn"),
        ]
        self.messages = None

    def chatStream(self, messages, tool_definitions=None):
        self.messages = messages
        yield from self.deltas


class _FailingStreamingClient:
    def chatStream(self, messages, tool_definitions=None):
        raise LLMError("stream unavailable")
        yield  # pragma: no cover


class SummarizerStreamingTest(unittest.TestCase):
    def test_uses_streaming_and_aggregates_text(self):
        client = _StreamingClient()
        summarizer = Summarizer(client)

        result = summarizer.summarize("", [
            UserMessage("目标"),
            ToolCallMessage(
                tool_call_id="call",
                tool_name="read_file",
                arguments={"path": "secret"},
            ),
            ToolResultMessage(
                tool_call_id="call",
                tool_name="read_file",
                result="raw tool output",
            ),
            AssistantMessage("已完成"),
        ])

        self.assertEqual(result, "摘要完成")
        request_text = "\n".join(message.content for message in client.messages)
        self.assertIn("目标", request_text)
        self.assertIn("已完成", request_text)
        self.assertNotIn("raw tool output", request_text)
        self.assertNotIn("secret", request_text)

    def test_stream_error_is_preserved(self):
        with self.assertRaisesRegex(LLMError, "stream unavailable"):
            Summarizer(_FailingStreamingClient()).summarize(
                "", [UserMessage("hello")]
            )

    def test_truncated_summary_is_rejected(self):
        client = _StreamingClient([
            StreamDelta(type="text", text="partial"),
            StreamDelta(type="done", stop_reason="max_tokens"),
        ])
        with self.assertRaisesRegex(LLMError, "truncated"):
            Summarizer(client).summarize("", [UserMessage("hello")])


if __name__ == "__main__":
    unittest.main()
