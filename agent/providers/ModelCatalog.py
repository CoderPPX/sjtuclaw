from __future__ import annotations

import hashlib
import json
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

from pydantic import ValidationError

from agent.persistence import atomicWriteJson
from agent.providers.ModelConfig import (
    DEFAULT_EFFORT,
    EFFORT_LEVELS,
    LLMRequestOptions,
    ModelCatalogConfig,
    ModelConfig,
    ModelDefinition,
    ModelSelection,
    ProviderConfig,
    selectionFrom,
)


class ModelCatalogError(Exception):
    """Raised when the provider catalog or a model selection is invalid."""


@dataclass(frozen=True)
class RunModelContext:
    selection: ModelSelection
    config: ModelConfig
    options: LLMRequestOptions
    client: Any
    catalogVersion: int


class ModelClientPool:
    """Thread-safe cache of immutable clients keyed by resolved config."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._clients: dict[str, Any] = {}

    @staticmethod
    def _fingerprint(config: ModelConfig) -> str:
        raw = json.dumps(config.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, config: ModelConfig):
        from agent.providers.LLMClient import LLMClient

        key = self._fingerprint(config)
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                client = LLMClient(config)
                self._clients[key] = client
            return client

    def clear(self) -> None:
        with self._lock:
            self._clients.clear()


class ModelCatalog:
    """Validated, reloadable provider/model catalog with request-local binding."""

    def __init__(self, path: Path | str = Path("config/models.json")) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()
        self._pool = ModelClientPool()
        self._active: ContextVar[RunModelContext | None] = ContextVar(
            "sjtuclaw_run_model_context", default=None
        )
        self._revision = 0
        raw = self._readPath(self._path)
        self._legacyAliases = self._selectionAliases(raw)
        self._config = self._parse(raw)

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    @property
    def defaultSelection(self) -> ModelSelection:
        with self._lock:
            return ModelSelection(
                provider_id=self._config.default.provider_id,
                model_name=self._config.default.model_name,
                effort=DEFAULT_EFFORT,
            )

    def configDict(self) -> dict[str, Any]:
        with self._lock:
            return self._config.model_dump(mode="json")

    def catalogDict(self) -> dict[str, Any]:
        with self._lock:
            config = self._config
            providers: dict[str, Any] = {}
            for provider_id, provider in config.providers.items():
                providers[provider_id] = {
                    "name": provider.name,
                    "protocol": provider.protocol,
                    "models": {
                        model_name: {
                            "max_tokens": model.max_tokens,
                            "capabilities": model.capabilities.model_dump(mode="json"),
                            "reasoning": model.reasoning.model_dump(mode="json"),
                        }
                        for model_name, model in provider.models.items()
                    },
                }
            return {
                "version": config.version,
                "revision": self._revision,
                "default": config.default.model_dump(mode="json"),
                "providers": providers,
            }

    def isValid(self, value: ModelSelection | dict[str, Any] | None) -> bool:
        try:
            self._resolveConfig(value)
            return True
        except ModelCatalogError:
            return False

    def validateSelection(self, value: ModelSelection | dict[str, Any]) -> ModelSelection:
        selection, _ = self._resolveConfig(value)
        return selection

    def resolve(self, value: ModelSelection | dict[str, Any] | None = None) -> RunModelContext:
        selection, config = self._resolveConfig(value)
        return RunModelContext(
            selection=selection,
            config=config,
            options=LLMRequestOptions(effort=selection.effort),
            client=self._pool.get(config),
            catalogVersion=self.revision,
        )

    def currentContext(self) -> RunModelContext:
        current = self._active.get()
        return current if current is not None else self.resolve()

    def bind(self, context: RunModelContext) -> Token:
        return self._active.set(context)

    def reset(self, token: Token) -> None:
        self._active.reset(token)

    @contextmanager
    def activate(
        self, value: ModelSelection | dict[str, Any] | None = None
    ) -> Iterator[RunModelContext]:
        context = self.resolve(value)
        token = self.bind(context)
        try:
            yield context
        finally:
            self.reset(token)

    def reload(self) -> ModelCatalogConfig:
        raw = self._readPath(self._path)
        candidate = self._parse(raw)
        with self._lock:
            self._config = candidate
            self._legacyAliases = self._selectionAliases(raw)
            self._revision += 1
        self._pool.clear()
        return candidate

    def replace(self, data: dict[str, Any], persist: bool = True) -> ModelCatalogConfig:
        candidate = self._parse(data)
        if persist:
            atomicWriteJson(self._path, candidate.model_dump(mode="json"))
        with self._lock:
            self._config = candidate
            self._legacyAliases = self._selectionAliases(data)
            self._revision += 1
        self._pool.clear()
        return candidate

    def _resolveConfig(
        self, value: ModelSelection | dict[str, Any] | None
    ) -> tuple[ModelSelection, ModelConfig]:
        try:
            selection = selectionFrom(value)
        except ValidationError as error:
            raise ModelCatalogError(str(error)) from error
        with self._lock:
            config = self._config
            selection = selection or self.defaultSelection
            provider = config.providers.get(selection.provider_id)
            if provider is None:
                raise ModelCatalogError(f"Provider '{selection.provider_id}' is unavailable")
            model = provider.models.get(selection.model_name)
            if model is None:
                migrated_name = self._legacyAliases.get(
                    (selection.provider_id, selection.model_name)
                )
                if migrated_name:
                    selection = selection.model_copy(update={"model_name": migrated_name})
                    model = provider.models.get(migrated_name)
            if model is None:
                raise ModelCatalogError(
                    f"Model '{selection.model_name}' is unavailable in provider "
                    f"'{selection.provider_id}'"
                )
            provider_type = "openai" if provider.protocol == "openai_chat" else "anthropic"
            flattened = ModelConfig(
                type=provider_type,
                base_url=provider.base_url,
                api_key=provider.api_key,
                model=selection.model_name,
                max_tokens=model.max_tokens,
                provider_id=selection.provider_id,
                model_name=selection.model_name,
                capabilities=model.capabilities,
                reasoning=model.reasoning,
            )
            return selection.model_copy(deep=True), flattened

    @classmethod
    def _readPath(cls, path: Path) -> Any:
        if not path.exists():
            raise ModelCatalogError(f"{path} not found")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ModelCatalogError(f"Failed to load {path}: {error}") from error
        return data

    @classmethod
    def _selectionAliases(cls, data: Any) -> dict[tuple[str, str], str]:
        if not isinstance(data, dict) or data.get("version") != 2:
            return {}
        aliases: dict[tuple[str, str], str] = {}
        for provider_id, provider in (data.get("providers") or {}).items():
            if not isinstance(provider, dict):
                continue
            for old_id, model in (provider.get("models") or {}).items():
                if isinstance(model, dict):
                    aliases[(str(provider_id), str(old_id))] = str(
                        model.get("model_id") or old_id
                    )
        return aliases

    @classmethod
    def _parse(cls, data: Any) -> ModelCatalogConfig:
        if not isinstance(data, dict):
            raise ModelCatalogError("models config must be a JSON object")
        version = data.get("version")
        if version == 3:
            normalized = data
        elif version == 2:
            normalized = cls._migrateV2(data)
        else:
            normalized = cls._migrateV1(data)
        try:
            return ModelCatalogConfig.model_validate(normalized)
        except ValidationError as error:
            raise ModelCatalogError(str(error)) from error

    @classmethod
    def _migrateV1(cls, data: dict[str, Any]) -> dict[str, Any]:
        models = data.get("models")
        default_key = data.get("default")
        if not isinstance(models, dict) or not models:
            raise ModelCatalogError("legacy models config must contain a non-empty 'models' object")
        if not isinstance(default_key, str) or default_key not in models:
            raise ModelCatalogError("legacy default model does not exist")

        providers: dict[str, dict[str, Any]] = {}
        fingerprint_to_id: dict[tuple[str, str, str], str] = {}
        default_provider_id = ""
        default_model_name = ""
        for key, raw in models.items():
            if not isinstance(raw, dict):
                raise ModelCatalogError(f"legacy model '{key}' must be an object")
            provider_type = str(raw.get("type", ""))
            if provider_type not in {"openai", "anthropic"}:
                raise ModelCatalogError(f"legacy model '{key}' has unsupported type")
            base_url = str(raw.get("base_url", "")).rstrip("/")
            api_key = str(raw.get("api_key", ""))
            upstream = str(raw.get("model", key))
            if not base_url or not upstream:
                raise ModelCatalogError(f"legacy model '{key}' is incomplete")
            fingerprint = (provider_type, base_url, api_key)
            provider_id = fingerprint_to_id.get(fingerprint)
            if provider_id is None:
                host = urlparse(base_url).hostname or "provider"
                stem = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-") or "provider"
                base_id = f"{stem}-{provider_type}"
                provider_id = base_id
                suffix = 2
                while provider_id in providers:
                    provider_id = f"{base_id}-{suffix}"
                    suffix += 1
                fingerprint_to_id[fingerprint] = provider_id
                providers[provider_id] = {
                    "name": host,
                    "protocol": "openai_chat" if provider_type == "openai" else "anthropic_messages",
                    "base_url": base_url,
                    "api_key": api_key,
                    "models": {},
                }
            model_name = upstream
            if model_name in providers[provider_id]["models"]:
                raise ModelCatalogError(
                    f"legacy models resolve to duplicate name '{model_name}' in provider '{provider_id}'"
                )
            providers[provider_id]["models"][model_name] = {
                "max_tokens": int(raw.get("max_tokens", 8192)),
                # Legacy clients exposed both tool and image paths without a
                # capability declaration. Preserve that behavior during the
                # compatibility migration; users can narrow it in Settings.
                "capabilities": {"tools": True, "vision": True},
                "reasoning": {
                    "wire_format": "none",
                    "budgets": {},
                },
            }
            if str(key) == default_key:
                default_provider_id = provider_id
                default_model_name = model_name

        return {
            "version": 3,
            "default": {
                "provider_id": default_provider_id,
                "model_name": default_model_name,
            },
            "providers": providers,
        }

    @classmethod
    def _migrateV2(cls, data: dict[str, Any]) -> dict[str, Any]:
        providers: dict[str, dict[str, Any]] = {}
        aliases: dict[tuple[str, str], str] = {}
        raw_providers = data.get("providers", {})
        if not isinstance(raw_providers, dict):
            raise ModelCatalogError("version 2 providers must be an object")
        for provider_id, raw_provider in raw_providers.items():
            if not isinstance(raw_provider, dict):
                raise ModelCatalogError(f"provider '{provider_id}' must be an object")
            migrated_models: dict[str, Any] = {}
            for old_id, raw_model in raw_provider.get("models", {}).items():
                if not isinstance(raw_model, dict):
                    raise ModelCatalogError(f"model '{provider_id}/{old_id}' must be an object")
                model_name = str(raw_model.get("model_id") or old_id).strip()
                if not model_name:
                    raise ModelCatalogError(f"model '{provider_id}/{old_id}' has no model name")
                if model_name in migrated_models:
                    raise ModelCatalogError(
                        f"models in provider '{provider_id}' resolve to duplicate name '{model_name}'"
                    )
                reasoning = raw_model.get("reasoning") or {}
                wire_format = reasoning.get("wire_format", "none")
                budgets = dict(reasoning.get("budgets", {}))
                if wire_format == "anthropic_thinking":
                    defaults = {"low": 2048, "medium": 8192, "high": 16384, "xhigh": 24576}
                    for effort in EFFORT_LEVELS:
                        budgets.setdefault(effort, defaults[effort])
                migrated_models[model_name] = {
                    "max_tokens": int(raw_model.get("max_tokens", 8192)),
                    "capabilities": raw_model.get("capabilities", {"tools": True, "vision": False}),
                    "reasoning": {
                        "wire_format": wire_format,
                        "budgets": budgets,
                    },
                }
                aliases[(str(provider_id), str(old_id))] = model_name
            providers[str(provider_id)] = {
                "name": raw_provider.get("name", provider_id),
                "protocol": raw_provider.get("protocol", "openai_chat"),
                "base_url": raw_provider.get("base_url", ""),
                "api_key": raw_provider.get("api_key", ""),
                "models": migrated_models,
            }
        raw_default = data.get("default") or {}
        provider_id = str(raw_default.get("provider_id", ""))
        old_model_id = str(raw_default.get("model_id", ""))
        return {
            "version": 3,
            "default": {
                "provider_id": provider_id,
                "model_name": aliases.get((provider_id, old_model_id), old_model_id),
            },
            "providers": providers,
        }


class CatalogLLMClient:
    """Compatibility facade that delegates to the request-local model client."""

    def __init__(self, catalog: ModelCatalog) -> None:
        self._catalog = catalog

    def chat(self, messages, tool_definitions=None, options=None):
        context = self._catalog.currentContext()
        return context.client.chat(
            messages, tool_definitions, options=options or context.options
        )

    def chatStream(self, messages, tool_definitions=None, options=None):
        context = self._catalog.currentContext()
        yield from context.client.chatStream(
            messages, tool_definitions, options=options or context.options
        )

    def chatDict(self, messages: list[dict[str, Any]]) -> str:
        """Legacy dict-message facade, mirroring LLMClient.chatDict.

        Workflows and tools that predate the BaseMessage API call chatDict; the
        request-local client behind the catalog already implements it.
        """
        context = self._catalog.currentContext()
        return context.client.chatDict(messages)

    def visionMarkdown(self, image, prompt, mime, max_tokens=None, options=None):
        context = self._catalog.currentContext()
        if not context.config.capabilities.vision:
            raise ModelCatalogError(
                f"Model '{context.selection.provider_id}/{context.selection.model_name}' "
                "does not declare vision support"
            )
        return context.client.visionMarkdown(
            image, prompt, mime, max_tokens=max_tokens,
            options=options or context.options,
        )
