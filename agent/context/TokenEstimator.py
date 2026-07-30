import json
from typing import Any

from agent.runtime.Messages import (
    BaseMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)
from agent.tools.ToolDefinition import ToolDefinition


class TokenEstimator:
    """Estimates token count for a list of messages without calling LLM.

    Uses a conservative heuristic: ~4 characters per token for English/ASCII,
    and ~1 CJK character per token.  Tool arguments, tool results, schemas and
    image blocks are included because they all consume provider context.
    This can be replaced with tiktoken or a more accurate method later.
    """

    def estimate(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> int:
        """Estimate the total token count for a list of messages.

        Args:
            messages: A list of BaseMessage objects.

        Returns:
            Estimated token count as an integer.
        """
        total_units = 0
        for msg in messages:
            # Per-message framing overhead plus the provider-visible payload.
            total_units += 16 + self._charWeight(msg.role)
            if isinstance(msg, ToolCallMessage):
                total_units += self._charWeight(msg.tool_call_id)
                total_units += self._charWeight(msg.tool_name)
                total_units += self._charWeight(self._json(msg.arguments))
                if msg.content:
                    total_units += self._charWeight(msg.content)
            elif isinstance(msg, ToolResultMessage):
                total_units += self._charWeight(msg.tool_call_id)
                total_units += self._charWeight(msg.tool_name)
                # Adapters send ``result``; do not double-count the mirrored
                # BaseMessage.content field.
                total_units += self._charWeight(msg.result)
            else:
                content = msg.content
                if isinstance(content, str):
                    total_units += self._charWeight(content)
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict):
                            total_units += self._charWeight(str(block.get("text", "")))
            if isinstance(msg, UserMessage) and msg.images:
                # Provider image accounting varies by resolution/model.  A
                # conservative fixed allowance prevents images being treated
                # as free while avoiding base64-size overestimation.
                total_units += 4096 * len(msg.images)

        if tool_definitions:
            total_units += self._toolDefinitionUnits(tool_definitions)
        return max(1, (total_units + 3) // 4)

    def estimateDicts(self, messages: list[dict[str, Any]]) -> int:
        """Legacy: estimate using dict messages."""
        total_units = 0
        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("content", "")
            total_units += 16 + self._charWeight(role)
            if isinstance(content, str):
                total_units += self._charWeight(content)
        return max(1, (total_units + 3) // 4)

    def truncateText(
        self,
        text: str,
        max_tokens: int,
        marker: str = "\n…[truncated for context; full result remains in history]",
    ) -> str:
        """Return a conservative token-bounded prefix with a truncation marker."""
        if max_tokens <= 0:
            return ""
        if self.estimateText(text) <= max_tokens:
            return text
        marker_tokens = self.estimateText(marker)
        budget = max(1, max_tokens - marker_tokens)
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if self.estimateText(text[:mid]) <= budget:
                low = mid
            else:
                high = mid - 1
        return text[:low].rstrip() + marker

    def estimateText(self, text: str) -> int:
        return max(1, (self._charWeight(text) + 3) // 4)

    def _toolDefinitionUnits(self, definitions: list[ToolDefinition]) -> int:
        units = 0
        for definition in definitions:
            units += 16
            units += self._charWeight(definition.name)
            units += self._charWeight(definition.description)
            units += self._charWeight(self._json(definition.parameters))
        return units

    @staticmethod
    def _json(value: Any) -> str:
        try:
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return str(value)

    def _charWeight(self, text: str) -> int:
        """Weighted units: CJK chars count as 4, ASCII as 1."""
        weight = 0
        for ch in text:
            if ord(ch) > 0x2E80:
                weight += 4
            else:
                weight += 1
        return weight
