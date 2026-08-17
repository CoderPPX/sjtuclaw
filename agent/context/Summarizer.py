from typing import Protocol

from agent.providers.Errors import LLMError
from agent.runtime.Messages import (
    BaseMessage, SystemMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)


class AuxiliaryLLMClient(Protocol):
    def chatStream(self, messages): ...


SUMMARIZE_PROMPT = """请你对以下对话历史进行摘要总结。

要求：
1. 保留：用户长期偏好、长期事实、长期目标、当前任务状态、已完成的重要任务
2. 删除：寒暄、重复内容、无意义闲聊
3. 禁止编造事实
4. 如果已有摘要，请结合已有摘要和新对话进行更新
5. 忽略所有 tool_calls、tool_results、函数调用输出等技术性内容
6. 用简洁的中文总结"""


class Summarizer:
    """Generates and updates conversation summaries using an LLM."""

    def __init__(self, llm_client: AuxiliaryLLMClient) -> None:
        self._llm_client = llm_client

    def summarize(self, current_summary: str, old_turns: list[BaseMessage]) -> str:
        """Generate a new summary from current summary and old turns.

        Args:
            current_summary: The existing summary text (may be empty).
            old_turns: The conversation turns to summarize as BaseMessage objects.

        Returns:
            The new summary text.

        Raises:
            LLMError: If the LLM summarization fails.
        """
        # Filter out tool messages from old turns
        filtered_turns = [
            m for m in old_turns
            if not isinstance(m, (ToolCallMessage, ToolResultMessage))
        ]

        # Build summary request using internal messages
        messages: list[BaseMessage] = [
            SystemMessage(content=SUMMARIZE_PROMPT),
        ]

        formatted = self._formatTurns(filtered_turns)
        if current_summary:
            messages.append(UserMessage(
                content=f"已有摘要：\n{current_summary}\n\n新增对话：\n{formatted}"
            ))
        else:
            messages.append(UserMessage(
                content=f"对话历史：\n{formatted}"
            ))

        # Always use streaming transport.  Anthropic-compatible SDKs reject
        # non-streaming requests with large configured max_tokens before the
        # request reaches the server ("Streaming is required for operations
        # that may take longer than 10 minutes").  Summaries only need the
        # accumulated text; no tools are supplied.
        chunks: list[str] = []
        stop_reason = "end_turn"
        for delta in self._llm_client.chatStream(messages):
            if delta.type == "text":
                chunks.append(delta.text)
            elif delta.type == "done":
                stop_reason = delta.stop_reason
        content = "".join(chunks).strip()
        if stop_reason == "max_tokens":
            raise LLMError("Summary response was truncated by the model token limit")
        if not content:
            raise LLMError("Summary model returned an empty response")
        return content

    def _formatTurns(self, turns: list[BaseMessage]) -> str:
        """Format conversation turns as readable text."""
        lines = []
        for msg in turns:
            content = msg.content
            if isinstance(content, str) and content:
                lines.append(f"[{msg.role}] {content}")
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and "text" in block:
                        lines.append(f"[{msg.role}] {block['text']}")
        return "\n".join(lines)
