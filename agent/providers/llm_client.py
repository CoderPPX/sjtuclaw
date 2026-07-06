from openai import OpenAI
from anthropic import Anthropic

from agent.providers.model_config import ModelConfig
from agent.providers.adapter import ProviderAdapter
from agent.providers.openai_adapter import OpenAIAdapter
from agent.providers.anthropic_adapter import AnthropicAdapter
from agent.runtime.messages import BaseMessage
from agent.runtime.chat_response import ChatResponse
from agent.tools.tool_definition import ToolDefinition


class LLMError(Exception):
    """Raised when an LLM API call fails."""
    pass


class LLMClient:
    """Unified LLM client that wraps OpenAI and Anthropic APIs.

    The client is initialized with a ModelConfig and uses the
    appropriate ProviderAdapter for message conversion.
    """

    def __init__(self, config: ModelConfig) -> None:
        self._config = config
        self._client = self._initClient()
        self._adapter = self._initAdapter()

    def _initClient(self) -> OpenAI | Anthropic:
        if self._config.type == "openai":
            return OpenAI(
                base_url=self._config.base_url,
                api_key=self._config.api_key,
            )
        elif self._config.type == "anthropic":
            return Anthropic(
                base_url=self._config.base_url,
                api_key=self._config.api_key,
            )
        else:
            raise LLMError(f"Unsupported provider type: {self._config.type}")

    def _initAdapter(self) -> ProviderAdapter:
        if self._config.type == "openai":
            return OpenAIAdapter()
        elif self._config.type == "anthropic":
            return AnthropicAdapter()
        else:
            raise LLMError(f"Unsupported provider type: {self._config.type}")

    def chat(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> ChatResponse:
        """Send a chat completion request and return a ChatResponse.

        Args:
            messages: Internal protocol messages.
            tool_definitions: Optional tool definitions.

        Returns:
            A ChatResponse with assistant text and/or tool calls.

        Raises:
            LLMError: If the API call fails.
        """
        try:
            request = self._adapter.buildRequest(messages, tool_definitions)

            if self._config.type == "openai":
                params = {
                    "model": self._config.model,
                    "messages": request["messages"],
                }
                if "tools" in request:
                    params["tools"] = request["tools"]
                response = self._client.chat.completions.create(**params)

            elif self._config.type == "anthropic":
                params = {
                    "model": self._config.model,
                    "max_tokens": 4096,
                    "messages": request["messages"],
                }
                if "system" in request:
                    params["system"] = request["system"]
                if "tools" in request:
                    params["tools"] = request["tools"]
                response = self._client.messages.create(**params)

            return self._adapter.parseResponse(response)

        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"LLM request failed: {e}")

    # Backward compatibility: old chat() that takes list[dict]
    def chatDict(self, messages: list[dict]) -> str:
        """Legacy method: accepts dict messages, returns text.

        Deprecated: use chat() with BaseMessage objects instead.
        """
        from agent.runtime.messages import UserMessage, AssistantMessage, SystemMessage
        internal: list[BaseMessage] = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            if role == "system":
                internal.append(SystemMessage(content=content))
            elif role == "assistant":
                internal.append(AssistantMessage(content=content))
            else:
                internal.append(UserMessage(content=content))

        response = self.chat(internal)
        return response.assistant_message
