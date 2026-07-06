from openai import OpenAI
from anthropic import Anthropic

from agent.providers.model_config import ModelConfig


class LLMError(Exception):
    """Raised when an LLM API call fails."""
    pass


class LLMClient:
    """Unified LLM client that wraps OpenAI and Anthropic APIs.

    The client is initialized with a ModelConfig and provides a single
    chat() interface regardless of the underlying provider.
    """

    def __init__(self, config: ModelConfig) -> None:
        self._config = config
        self._client = self._initClient()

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

    def chat(self, messages: list[dict]) -> str:
        """Send a chat completion request and return the assistant's text.

        Args:
            messages: A list of message dicts with 'role' and 'content' keys.

        Returns:
            The assistant's response text.

        Raises:
            LLMError: If the API call fails, returns an empty response, or
                any HTTP/network error occurs.
        """
        try:
            if self._config.type == "openai":
                response = self._client.chat.completions.create(
                    model=self._config.model,
                    messages=messages,
                )
                content = response.choices[0].message.content
                if content is None:
                    raise LLMError("OpenAI returned empty response")
                return content

            elif self._config.type == "anthropic":
                response = self._client.messages.create(
                    model=self._config.model,
                    max_tokens=4096,
                    messages=messages,
                )
                if not response.content:
                    raise LLMError("Anthropic returned empty response")
                text_parts = [
                    block.text for block in response.content if hasattr(block, "text")
                ]
                return "".join(text_parts)

        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"LLM request failed: {e}")
