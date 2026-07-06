class Conversation:
    """Maintains conversation message history in memory.

    Messages are stored as a list of dicts with 'role' and 'content' keys.
    The order is always alternating: user, assistant, user, assistant, ...
    """

    def __init__(self) -> None:
        self._messages: list[dict] = []

    def appendUser(self, text: str) -> None:
        """Append a user message to the history."""
        self._messages.append({"role": "user", "content": text})

    def appendAssistant(self, text: str) -> None:
        """Append an assistant message to the history."""
        self._messages.append({"role": "assistant", "content": text})

    def messages(self) -> list[dict]:
        """Return the full message history list."""
        return self._messages[:]

    def clear(self) -> None:
        """Clear all message history."""
        self._messages.clear()
