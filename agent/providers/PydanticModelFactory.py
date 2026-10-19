"""Native providers with explicit proxy routing and run-owned HTTP clients."""
from __future__ import annotations

from typing import Any

from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider

from agent.providers.Errors import LLMError
import httpx2
import httpx
from agent.providers.ProxyEnvironment import httpClientOptions


def buildPydanticModel(config: Any, settings: dict[str, Any]) -> Any:
    """Build a pydantic-ai model for a resolved ModelConfig.

    Args:
        config: The resolved ModelConfig (type/base_url/api_key/model/max_tokens).
        settings: pydantic-ai model settings already mapped by the caller
            (e.g. max_tokens, timeout, reasoning budgets).

    Returns:
        An OpenAIChatModel or AnthropicModel ready for Agent(...).
    """
    if config.type not in {"openai", "anthropic"}:
        raise LLMError(f"Unsupported provider type: {config.type}")
    library = httpx2 if config.type == "openai" else httpx
    client = library.AsyncClient(**httpClientOptions(asynchronous=True, library=library))
    if config.type == "openai":
        model = OpenAIChatModel(config.model,
            provider=OpenAIProvider(base_url=config.base_url, api_key=config.api_key, http_client=client),
            settings=OpenAIChatModelSettings(**settings))
    else:
        model = AnthropicModel(config.model,
            provider=AnthropicProvider(base_url=config.base_url, api_key=config.api_key, http_client=client),
            settings=AnthropicModelSettings(**settings))
    model._sjtu_http_client = client
    return model


async def closePydanticModel(model: Any) -> None:
    client = getattr(model, "_sjtu_http_client", None)
    if client is not None:
        await client.aclose()
