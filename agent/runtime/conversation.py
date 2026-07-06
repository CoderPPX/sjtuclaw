from typing import Any
from agent.runtime.messages import (
    BaseMessage, UserMessage, AssistantMessage,
    SystemMessage, ToolCallMessage, ToolResultMessage,
)


class Conversation:
    """Maintains conversation message history using Protocol Messages.

    Internally stores list[BaseMessage]. The legacy methods
    appendUser() and appendAssistant() are kept for backward
    compatibility and wrap text in protocol message objects.

    New code should use add_message() and get_messages().
    """

    def __init__(self) -> None:
        self._messages: list[BaseMessage] = []

    def appendUser(self, text: str) -> None:
        """Legacy: append a user message as plain text."""
        self._messages.append(UserMessage(content=text))

    def appendAssistant(self, text: str) -> None:
        """Legacy: append an assistant message as plain text."""
        self._messages.append(AssistantMessage(content=text))

    def messages(self) -> list[dict[str, Any]]:
        """Legacy: return messages as plain dicts.

        Deprecated: use get_messages() for typed access.
        """
        return [m.toDict() for m in self._messages]

    def addMessage(self, message: BaseMessage) -> None:
        """Add a protocol message to the conversation."""
        self._messages.append(message)

    def getMessages(self) -> list[BaseMessage]:
        """Return all messages as protocol message objects."""
        return self._messages[:]

    def clear(self) -> None:
        """Clear all message history."""
        self._messages.clear()
