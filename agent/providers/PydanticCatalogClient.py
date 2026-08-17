"""Small PydanticAI-backed client for non-agent auxiliary LLM calls."""

from __future__ import annotations

from typing import Any, Iterator

from pydantic_ai import Agent, BinaryContent

from agent.conversations.HistoryCodec import legacyMessagesToHistory
from agent.providers.Errors import LLMError
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.AuxiliaryTypes import AuxiliaryStreamDelta
from agent.runtime.Messages import (
    AssistantMessage,
    BaseMessage,
    SystemMessage,
    UserMessage,
)
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider


class PydanticCatalogClient:
    """Provider-configured direct model requests without a custom adapter."""

    def __init__(self, catalog: ModelCatalog) -> None:
        self._catalog = catalog

    def _model(self) -> tuple[Any, dict[str, Any]]:
        context = self._catalog.currentContext()
        config = context.config
        common: dict[str, Any] = {
            "max_tokens": config.max_tokens,
        }
        if config.type == "openai":
            model = OpenAIChatModel(
                config.model,
                provider=OpenAIProvider(
                    base_url=config.base_url,
                    api_key=config.api_key,
                ),
                settings=OpenAIChatModelSettings(**common),
            )
        elif config.type == "anthropic":
            model = AnthropicModel(
                config.model,
                provider=AnthropicProvider(
                    base_url=config.base_url,
                    api_key=config.api_key,
                ),
                settings=AnthropicModelSettings(**common),
            )
        else:
            raise LLMError(f"Unsupported provider type: {config.type}")
        return model, common

    def chatStream(
        self,
        messages: list[BaseMessage],
        tool_definitions=None,
        options=None,
    ) -> Iterator[AuxiliaryStreamDelta]:
        del tool_definitions, options
        try:
            model, settings = self._model()
            agent = Agent(model, output_type=str)
            history = legacyMessagesToHistory(messages)
            with agent.run_stream_sync(
                message_history=history,
                model_settings=settings,
            ) as result:
                for text in result.stream_text():
                    if text:
                        yield AuxiliaryStreamDelta(type="text", text=text)
                yield AuxiliaryStreamDelta(type="done", stop_reason="end_turn")
        except Exception as error:
            raise LLMError(f"PydanticAI auxiliary request failed: {error}") from error

    def chatDict(self, messages: list[dict[str, Any]]) -> str:
        internal: list[BaseMessage] = []
        for message in messages:
            role = message.get("role", "user")
            content = str(message.get("content", ""))
            if role == "system":
                internal.append(SystemMessage(content=content))
            elif role == "assistant":
                internal.append(AssistantMessage(content=content))
            else:
                internal.append(UserMessage(content=content))
        chunks = [delta.text for delta in self.chatStream(internal) if delta.type == "text"]
        return "".join(chunks)

    def visionMarkdown(
        self,
        image: bytes,
        prompt: str,
        mime: str,
        max_tokens: int | None = None,
        options=None,
    ) -> str:
        del options
        try:
            model, settings = self._model()
            if max_tokens is not None:
                settings = {**settings, "max_tokens": max_tokens}
            agent = Agent(model, output_type=str)
            result = agent.run_sync(
                [prompt, BinaryContent(data=image, media_type=mime)],
                model_settings=settings,
            )
            return str(result.output)
        except Exception as error:
            raise LLMError(f"PydanticAI vision request failed: {error}") from error
