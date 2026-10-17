import json
from typing import Any

from pydantic_ai import ModelMessagesTypeAdapter
from pydantic_ai.messages import ModelMessage, BinaryContent, ImageUrl, UserPromptPart


class TokenEstimator:
    """Estimates token count for a list of messages without calling LLM.

    Uses a conservative heuristic: ~4 characters per token for English/ASCII,
    and ~1 CJK character per token.  Tool arguments, tool results, schemas and
    image blocks are included because they all consume provider context.
    This can be replaced with tiktoken or a more accurate method later.
    """

    def estimate(self, messages: list[ModelMessage], tool_definitions: list[Any] | None = None) -> int:
        # Account native extension parts too; image bytes get a fixed allowance,
        # not their base64 storage size. Never mutate the canonical message.
        payload = ModelMessagesTypeAdapter.dump_python(messages, mode="json")
        def bounded(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: ("[image allowance]" if key == "data" and value.get("kind") == "binary" else bounded(item))
                        for key, item in value.items() if key not in {"metadata", "timestamp", "run_id", "conversation_id", "instructions", "usage"}}
            if isinstance(value, list):
                return [bounded(item) for item in value]
            return value
        units = self._charWeight(self._json(bounded(payload))) + 16 * len(messages)
        units += 4096 * sum(isinstance(item, (BinaryContent, ImageUrl)) for msg in messages for part in msg.parts if isinstance(part, UserPromptPart) and not isinstance(part.content, str) for item in part.content)
        if tool_definitions:
            units += self._charWeight(self._json(tool_definitions))
        return max(1, (units+3)//4)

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
