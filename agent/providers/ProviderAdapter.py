from abc import ABC, abstractmethod
from typing import Any, Iterator

from agent.runtime.Messages import BaseMessage
from agent.runtime.ChatResponse import ChatResponse, StreamDelta
from agent.tools.ToolDefinition import ToolDefinition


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

    def parseStream(self, stream: Any) -> Iterator[StreamDelta]:
        """Yield StreamDelta chunks from a provider stream object.

        Default implementation raises; adapters override to support streaming.
        The stream argument is whatever the provider's streaming call returns
        (an iterator for OpenAI, a MessageStream for Anthropic).
        """
        raise NotImplementedError(f"{type(self).__name__} does not support streaming")
