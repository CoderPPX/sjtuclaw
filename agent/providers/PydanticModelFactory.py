"""Shared pydantic-ai model construction with proxy-env sanitization.

Every pydantic-ai model in the runtime is built through buildPydanticModel().
pydantic-ai providers construct an httpx.AsyncClient at construction time, and
httpx reads proxy environment variables then; an unsupported socks:// ALL_PROXY
(with socksio absent) crashes that construction with
``ValueError: Unknown scheme for proxy URL``. The compatibleProxyEnvironment
guard therefore lives in exactly one place -- here -- so new model construction
sites are protected without repeating the with-block (and without the kind of
call-site drift that first shipped this bug via the pydanticai migration).
"""

from __future__ import annotations

from typing import Any

from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider

from agent.providers.Errors import LLMError
from agent.providers.ProxyEnvironment import compatibleProxyEnvironment


def buildPydanticModel(config: Any, settings: dict[str, Any]) -> Any:
    """Build a pydantic-ai model for a resolved ModelConfig.

    Args:
        config: The resolved ModelConfig (type/base_url/api_key/model/max_tokens).
        settings: pydantic-ai model settings already mapped by the caller
            (e.g. max_tokens, timeout, reasoning budgets).

    Returns:
        An OpenAIChatModel or AnthropicModel ready for Agent(...).
    """
    # Proxy env is normalized while the provider constructs its httpx client
    # (same failure LLMClient._initClient guards against). socks:// ALL_PROXY
    # without socksio crashes httpx at construction; the guard hides it for the
    # duration and restores it afterwards.
    with compatibleProxyEnvironment():
        if config.type == "openai":
            return OpenAIChatModel(
                config.model,
                provider=OpenAIProvider(
                    base_url=config.base_url,
                    api_key=config.api_key,
                ),
                settings=OpenAIChatModelSettings(**settings),
            )
        if config.type == "anthropic":
            return AnthropicModel(
                config.model,
                provider=AnthropicProvider(
                    base_url=config.base_url,
                    api_key=config.api_key,
                ),
                settings=AnthropicModelSettings(**settings),
            )
        raise LLMError(f"Unsupported provider type: {config.type}")
