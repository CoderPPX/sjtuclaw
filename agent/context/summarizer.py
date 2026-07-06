from agent.providers.llm_client import LLMClient, LLMError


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

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm_client = llm_client

    def summarize(self, current_summary: str, old_turns: list[dict]) -> str:
        """Generate a new summary from current summary and old turns.

        Args:
            current_summary: The existing summary text (may be empty).
            old_turns: The conversation turns to summarize.

        Returns:
            The new summary text.

        Raises:
            LLMError: If the LLM summarization fails.
        """
        messages: list[dict] = [
            {"role": "system", "content": SUMMARIZE_PROMPT},
        ]

        if current_summary:
            messages.append({
                "role": "user",
                "content": f"已有摘要：\n{current_summary}\n\n新增对话：\n{self._formatTurns(old_turns)}",
            })
        else:
            messages.append({
                "role": "user",
                "content": f"对话历史：\n{self._formatTurns(old_turns)}",
            })

        try:
            return self._llm_client.chat(messages)
        except LLMError:
            raise

    def _formatTurns(self, turns: list[dict]) -> str:
        """Format conversation turns as readable text."""
        lines = []
        for msg in turns:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if isinstance(content, str):
                lines.append(f"[{role}] {content}")
            else:
                lines.append(f"[{role}] <complex content>")
        return "\n".join(lines)
