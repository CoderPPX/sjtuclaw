"""Small PydanticAI-backed client for non-agent auxiliary LLM calls."""

from __future__ import annotations

from typing import Any, Iterator
from dataclasses import asdict
from agent.providers.AuxiliaryUsage import auxiliaryUsage

from pydantic_ai import Agent, BinaryContent

from agent.providers.Errors import LLMError
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.PydanticModelFactory import buildPydanticModel
from agent.providers.AuxiliaryTypes import AuxiliaryStreamDelta
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, SystemPromptPart, UserPromptPart, TextPart


class PydanticCatalogClient:
    """Provider-configured direct model requests without a custom adapter."""

    def __init__(self, catalog: ModelCatalog) -> None:
        self._catalog = catalog

    def _model(self) -> tuple[Any, dict[str, Any]]:
        context = self._catalog.currentContext()
        config = context.config
        settings: dict[str, Any] = {
            "max_tokens": min(config.max_tokens, 4096),
            "timeout": 90,
        }
        return buildPydanticModel(config, settings), settings

    @property
    def summaryInputBudget(self) -> int:
        config = self._catalog.currentContext().config
        return max(1, min(24000, config.context_size - min(config.max_tokens, 4096) - 2048))

    def chatStream(
        self,
        messages: list[ModelMessage],
    ) -> Iterator[AuxiliaryStreamDelta]:
        try:
            model, settings = self._model()
            agent = Agent(model, output_type=str)
            with agent.run_stream_sync(
                message_history=messages,
                model_settings=settings,
            ) as result:
                for text in result.stream_text(delta=True):
                    if text:
                        yield AuxiliaryStreamDelta(type="text", text=text)
                collector = auxiliaryUsage.get()
                if collector is not None:
                    collector.append({"model": self._catalog.currentContext().config.model, **asdict(result.usage())})
                stop = "max_tokens" if result.response.finish_reason == "length" else "end_turn"
                yield AuxiliaryStreamDelta(type="done", stop_reason=stop)
        except Exception as error:
            raise LLMError(f"PydanticAI auxiliary request failed: {error}") from error

    def chatDict(self, messages: list[dict[str, Any]]) -> str:
        internal: list[ModelMessage] = []
        for message in messages:
            role = message.get("role", "user")
            content = str(message.get("content", ""))
            if role == "system":
                internal.append(ModelRequest(parts=[SystemPromptPart(content=content)]))
            elif role == "assistant":
                internal.append(ModelResponse(parts=[TextPart(content=content)]))
            else:
                internal.append(ModelRequest(parts=[UserPromptPart(content=content)]))
        chunks = [delta.text for delta in self.chatStream(internal) if delta.type == "text"]
        return "".join(chunks)

    def visionMarkdown(
        self,
        image: bytes,
        prompt: str,
        mime: str,
        max_tokens: int | None = None,
    ) -> str:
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
