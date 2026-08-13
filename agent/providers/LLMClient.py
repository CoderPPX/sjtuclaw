"""Unified LLM client wrapping OpenAI and Anthropic SDKs.

IMPORTANT: This client uses ONLY the api_key/base_url from config/models.json.
The OpenAI/Anthropic SDKs normally fall back to environment variables
(OPENAI_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL, ...) when a value
is not explicitly provided. In environments where those env vars are set
(e.g. inside Claude Code, which exports ANTHROPIC_AUTH_TOKEN), the SDK would
silently send the env-var credential instead of the models.json one.

To guarantee models.json is the single source of truth for credentials, we
temporarily strip all ANTHROPIC_*/OPENAI_* env vars while constructing the
SDK client, then restore them. The SDK reads env only at construction time,
so the client thereafter holds the explicit models.json values.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Iterator

from anthropic import Anthropic
from openai import OpenAI

from agent.providers.AnthropicAdapter import AnthropicAdapter
from agent.providers.ModelConfig import DEFAULT_EFFORT, LLMRequestOptions, ModelConfig
from agent.providers.OpenAIAdapter import OpenAIAdapter
from agent.providers.ProviderAdapter import ProviderAdapter
from agent.providers.ProxyEnvironment import compatibleProxyEnvironment
from agent.runtime.ChatResponse import ChatResponse, StreamDelta
from agent.runtime.Messages import BaseMessage
from agent.tools.ToolDefinition import ToolDefinition

# Env-var prefixes the SDKs consult for credentials/base_url. We strip these
# during client construction so models.json is the sole source of truth.
_ENV_PREFIXES: tuple[str, ...] = ("ANTHROPIC_", "OPENAI_")


@contextmanager
def _isolateSdkEnv() -> Iterator[None]:
    """Temporarily remove ANTHROPIC_*/OPENAI_* env vars, restore after."""
    saved: dict[str, str] = {}
    for key in list(os.environ):
        if key.startswith(_ENV_PREFIXES):
            saved[key] = os.environ.pop(key)
    try:
        yield
    finally:
        os.environ.update(saved)


class LLMError(Exception):
    """Raised when an LLM API call fails."""
    pass


class LLMClient:
    """Unified LLM client that wraps OpenAI and Anthropic APIs.

    Credentials come exclusively from ModelConfig (config/models.json).
    """

    def __init__(self, config: ModelConfig) -> None:
        self._config: ModelConfig = config
        self._client: OpenAI | Anthropic = self._initClient()
        self._adapter: ProviderAdapter = self._initAdapter()

    def _initClient(self) -> OpenAI | Anthropic:
        # Enforce models.json as the only credential source.
        if not self._config.api_key:
            raise LLMError(
                f"models.json api_key is empty for model '{self._config.model}'; "
                "no env-var fallback is allowed."
            )
        if not self._config.base_url:
            raise LLMError(
                f"models.json base_url is empty for model '{self._config.model}'."
            )

        # Construct the SDK client with ANTHROPIC_*/OPENAI_* env vars stripped,
        # so the SDK cannot substitute env credentials for the models.json ones.
        # Proxy env is normalized too (compatibleProxyEnvironment): clients are
        # built lazily at model resolution (e.g. GET /chats), where the runtime
        # build-time guard in app.runtime does not apply, and an unsupported
        # socks:// ALL_PROXY would otherwise crash httpx at construction.
        with _isolateSdkEnv(), compatibleProxyEnvironment():
            if self._config.type == "openai":
                return OpenAI(
                    base_url=self._config.base_url,
                    api_key=self._config.api_key,
                )
            elif self._config.type == "anthropic":
                # auth_token is deliberately NOT passed: the SDK would otherwise
                # read ANTHROPIC_AUTH_TOKEN from env and add an Authorization
                # header that overrides X-Api-Key. With env stripped, auth_token
                # stays None and only X-Api-Key (models.json key) is sent.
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
        options: LLMRequestOptions | None = None,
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
                params: dict[str, Any] = {
                    "model": self._config.model,
                    "messages": request["messages"],
                }
                if "tools" in request:
                    params["tools"] = request["tools"]
                params.update(self._reasoningParams(options))
                response = self._client.chat.completions.create(**params)

            elif self._config.type == "anthropic":
                params = {
                    "model": self._config.model,
                    "max_tokens": self._config.max_tokens,
                    "messages": request["messages"],
                }
                if "system" in request:
                    params["system"] = request["system"]
                if "tools" in request:
                    params["tools"] = request["tools"]
                params.update(self._reasoningParams(options))
                response = self._client.messages.create(**params)

            return self._adapter.parseResponse(response)

        except Exception as e:
            raise LLMError(f"LLM request failed: {e}")

    def chatStream(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
        options: LLMRequestOptions | None = None,
    ) -> Iterator[StreamDelta]:
        """Stream a chat completion, yielding StreamDelta chunks.

        Text deltas arrive incrementally; tool calls are emitted (fully
        assembled) after the text stream ends; a final "done" delta carries
        the stop reason.

        Raises:
            LLMError: If the stream fails.
        """
        try:
            request = self._adapter.buildRequest(messages, tool_definitions)
            if self._config.type == "openai":
                params: dict[str, Any] = {
                    "model": self._config.model,
                    "messages": request["messages"],
                    "stream": True,
                }
                if "tools" in request:
                    params["tools"] = request["tools"]
                params.update(self._reasoningParams(options))
                stream = self._client.chat.completions.create(**params)
                yield from self._adapter.parseStream(stream)

            elif self._config.type == "anthropic":
                params = {
                    "model": self._config.model,
                    "max_tokens": self._config.max_tokens,
                    "messages": request["messages"],
                }
                if "system" in request:
                    params["system"] = request["system"]
                if "tools" in request:
                    params["tools"] = request["tools"]
                params.update(self._reasoningParams(options))
                # messages.stream is a context manager (MessageStreamManager);
                # the inner MessageStream yields text via text_stream.
                with self._client.messages.stream(**params) as stream:
                    yield from self._adapter.parseStream(stream)
            else:
                raise LLMError(f"Unsupported provider type: {self._config.type}")
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"LLM stream failed: {e}")

    def visionMarkdown(
        self,
        image: bytes,
        prompt: str,
        mime: str,
        max_tokens: int | None = None,
        options: LLMRequestOptions | None = None,
    ) -> str:
        """OCR/understand an image via the configured vision model (plan §4.5/4.6).

        Anthropic uses messages.stream() and aggregates text_stream (streaming
        avoids the SDK's 10-minute non-stream check). OpenAI-compatible uses an
        image_url data URL. Returns the full Markdown string.
        """
        import base64 as _b64
        b64 = _b64.b64encode(image).decode("ascii")
        try:
            if self._config.type == "anthropic":
                mt = max_tokens or self._config.max_tokens
                params: dict[str, Any] = {
                    "model": self._config.model,
                    "max_tokens": mt,
                    "messages": [{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
                        {"type": "text", "text": prompt},
                    ]}],
                }
                params.update(self._reasoningParams(options))
                with self._client.messages.stream(
                    **params,
                ) as stream:
                    parts: list[str] = []
                    for text in stream.text_stream:
                        if text:
                            parts.append(text)
                    return "".join(parts)
            elif self._config.type == "openai":
                params = {
                    "model": self._config.model,
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ]}],
                }
                params.update(self._reasoningParams(options))
                resp = self._client.chat.completions.create(**params)
                return resp.choices[0].message.content or ""
            else:
                raise LLMError(f"Unsupported provider type: {self._config.type}")
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"visionMarkdown failed: {e}") from e

    def _reasoningParams(
        self, options: LLMRequestOptions | None
    ) -> dict[str, Any]:
        reasoning = self._config.reasoning
        effort = options.effort if options is not None else DEFAULT_EFFORT
        wire = reasoning.wire_format
        if wire == "none":
            return {}
        if wire == "enable_thinking":
            body: dict[str, Any] = {"enable_thinking": True}
            budget = reasoning.budgets.get(effort)
            if budget is not None:
                body["thinking_budget"] = budget
            return {"extra_body": body}
        if wire == "reasoning_effort":
            if self._config.type == "openai":
                return {"reasoning_effort": effort}
            return {"extra_body": {"reasoning_effort": effort}}
        if wire == "openrouter_reasoning":
            return {"extra_body": {"reasoning": {"effort": effort}}}
        if wire == "anthropic_thinking":
            budget = reasoning.budgets.get(effort)
            if budget is None:
                raise LLMError(
                    f"No thinking budget configured for effort '{effort}'"
                )
            return {"thinking": {"type": "enabled", "budget_tokens": budget}}
        raise LLMError(f"Unsupported reasoning wire format: {wire}")

    # Backward compatibility: old chat() that takes list[dict]
    def chatDict(self, messages: list[dict[str, Any]]) -> str:
        """Legacy method: accepts dict messages, returns text.

        Deprecated: use chat() with BaseMessage objects instead.
        """
        from agent.runtime.Messages import AssistantMessage, SystemMessage, UserMessage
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
