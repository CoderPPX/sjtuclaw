class TokenEstimator:
    """Estimates token count for a list of messages without calling LLM.

    Uses a simple heuristic: ~4 characters per token for English/ASCII,
    and ~2 characters per token for CJK characters.
    This can be replaced with tiktoken or a more accurate method later.
    """

    def estimate(self, messages: list[dict]) -> int:
        """Estimate the total token count for a list of messages.

        Args:
            messages: A list of message dicts with 'role' and 'content' keys.

        Returns:
            Estimated token count as an integer.
        """
        total_chars = 0
        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("content", "")
            if isinstance(content, str):
                total_chars += len(role) + 4  # role overhead
                total_chars += self._charWeight(content)
            elif isinstance(content, list):
                # For content that might be a list of blocks
                for block in content:
                    if isinstance(block, dict):
                        text = block.get("text", "")
                        total_chars += self._charWeight(text)

        return max(1, total_chars // 4)

    def _charWeight(self, text: str) -> int:
        """Weighted character count: CJK chars count as 2, ASCII as 1."""
        weight = 0
        for ch in text:
            if ord(ch) > 0x2E80:
                weight += 2
            else:
                weight += 1
        return weight
