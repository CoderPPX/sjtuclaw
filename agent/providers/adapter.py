from abc import ABC, abstractmethod
from typing import Any, Dict

from agent.runtime.messages import BaseMessage, SystemMessage
from agent.runtime.chat_response import ChatResponse
from agent.tools.tool_definition import ToolDefinition


class ProviderAdapter(ABC):
    """Abstract interface for provider-specific adapters.

    Adapters convert between internal protocol messages and
    provider-specific request/response formats.
    """

    @abstractmethod
    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict[str, Any]:
        """Convert internal messages to a provider-specific request dict.

        Returns a dict with fields appropriate for the provider.
        """
        ...

    @abstractmethod
    def parseResponse(self, response: Any) -> ChatResponse:
        """Convert a provider response to a ChatResponse."""
        ...
