from __future__ import annotations

import json
import threading
from types import SimpleNamespace
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent.providers.LLMClient import LLMClient, LLMError
from agent.providers.ModelCatalog import CatalogLLMClient, ModelCatalog, ModelCatalogError
from agent.providers.ModelConfig import LLMRequestOptions, ModelConfig, ReasoningConfig


def _config() -> dict:
    return {
        "version": 3,
        "default": {"provider_id": "provider-a", "model_name": "model-a"},
        "providers": {
            "provider-a": {
                "name": "Provider A", "protocol": "openai_chat",
                "base_url": "https://a.invalid/v1", "api_key": "test-a",
                "models": {"model-a": {
                    "max_tokens": 4096,
                    "capabilities": {"tools": True, "vision": True},
                    "reasoning": {"wire_format": "reasoning_effort"},
                }},
            },
            "provider-b": {
                "name": "Provider B", "protocol": "anthropic_messages",
                "base_url": "https://b.invalid", "api_key": "test-b",
                "models": {"model-b": {
                    "max_tokens": 8192,
                    "capabilities": {"tools": True, "vision": False},
                    "reasoning": {"wire_format": "none"},
                }},
            },
        },
    }


class ModelCatalogTest(unittest.TestCase):
    def _catalog(self, data: dict | None = None):
        temp = TemporaryDirectory()
        path = Path(temp.name) / "models.json"
        path.write_text(json.dumps(data or _config()), encoding="utf-8")
        return temp, ModelCatalog(path)

    def test_catalog_is_sanitized_and_resolves_default(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        context = catalog.resolve()
        self.assertEqual(context.selection.provider_id, "provider-a")
        self.assertEqual(context.options.effort, "medium")
        self.assertEqual(context.config.model, "model-a")
        self.assertNotIn("api_key", json.dumps(catalog.catalogDict()))

    def test_effort_is_conversation_state_for_non_reasoning_model(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        context = catalog.resolve({"provider_id": "provider-b", "model_name": "model-b", "effort": "high"})
        self.assertEqual(context.selection.effort, "high")
        self.assertEqual(context.client._reasoningParams(context.options), {})

    def test_legacy_models_are_grouped_by_connection(self) -> None:
        legacy = {"default": "one", "models": {
            "one": {"type": "openai", "base_url": "https://same.invalid/v1", "api_key": "k", "model": "one"},
            "two": {"type": "openai", "base_url": "https://same.invalid/v1", "api_key": "k", "model": "two"},
        }}
        temp, catalog = self._catalog(legacy); self.addCleanup(temp.cleanup)
        config = catalog.configDict()
        self.assertEqual(len(config["providers"]), 1)
        provider = next(iter(config["providers"].values()))
        self.assertEqual(set(provider["models"]), {"one", "two"})
        self.assertTrue(provider["models"]["one"]["capabilities"]["vision"])

    def test_version_two_uses_upstream_id_as_the_single_model_name(self) -> None:
        version_two = {
            "version": 2,
            "default": {"provider_id": "p", "model_id": "friendly", "effort": "none"},
            "providers": {"p": {
                "name": "Provider", "protocol": "openai_chat",
                "base_url": "https://example.invalid/v1", "api_key": "test",
                "models": {"friendly": {
                    "name": "Display name", "model_id": "upstream-model", "max_tokens": 4096,
                    "capabilities": {"tools": True, "vision": False},
                    "reasoning": {"efforts": ["none"], "default": "none", "wire_format": "none"},
                }},
            }},
        }
        temp, catalog = self._catalog(version_two); self.addCleanup(temp.cleanup)
        self.assertEqual(catalog.configDict()["default"]["model_name"], "upstream-model")
        self.assertEqual(set(catalog.configDict()["providers"]["p"]["models"]), {"upstream-model"})
        context = catalog.resolve({"provider_id": "p", "model_id": "friendly", "effort": "none"})
        self.assertEqual(context.selection.model_name, "upstream-model")
        self.assertEqual(context.selection.effort, "medium")
        self.assertEqual(context.config.model, "upstream-model")

    def test_context_binding_is_thread_local(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        barrier = threading.Barrier(2)
        seen: list[tuple[str, str]] = []

        def worker(selection: dict) -> None:
            with catalog.activate(selection):
                barrier.wait(timeout=2)
                seen.append((selection["provider_id"], catalog.currentContext().selection.provider_id))

        first = threading.Thread(target=worker, args=({"provider_id":"provider-a", "model_name":"model-a", "effort":"low"},))
        second = threading.Thread(target=worker, args=({"provider_id":"provider-b", "model_name":"model-b", "effort":"xhigh"},))
        first.start(); second.start(); first.join(3); second.join(3)
        self.assertCountEqual(seen, [("provider-a", "provider-a"), ("provider-b", "provider-b")])


class CatalogLLMClientTest(unittest.TestCase):
    @staticmethod
    def _catalog(data: dict | None = None):
        temp = TemporaryDirectory()
        path = Path(temp.name) / "models.json"
        path.write_text(json.dumps(data or _config()), encoding="utf-8")
        return temp, ModelCatalog(path)

    def test_chat_dict_delegates_to_request_local_client(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        recorded: list[list[dict]] = []

        class _StubClient:
            def chatDict(self, messages):
                recorded.append(messages)
                return "stub-answer"

        facade = CatalogLLMClient(catalog)
        messages = [{"role": "user", "content": "hi"}, {"role": "system", "content": "sys"}]
        # Whatever the catalog resolves to, chatDict must forward verbatim to the
        # request-local client behind currentContext and return its answer.
        with patch.object(catalog, "currentContext", return_value=SimpleNamespace(client=_StubClient())):
            answer = facade.chatDict(messages)

        self.assertEqual(answer, "stub-answer")
        self.assertEqual(recorded, [messages])


class ReasoningPolicyTest(unittest.TestCase):
    @staticmethod
    def _client(provider_type: str, reasoning: ReasoningConfig) -> LLMClient:
        client = object.__new__(LLMClient)
        client._config = ModelConfig(type=provider_type, base_url="https://example.invalid", api_key="test", model="model", reasoning=reasoning)
        return client

    def test_openai_reasoning_effort_is_top_level(self) -> None:
        client = self._client("openai", ReasoningConfig(wire_format="reasoning_effort"))
        self.assertEqual(client._reasoningParams(LLMRequestOptions(effort="high")), {"reasoning_effort": "high"})

    def test_nonstandard_formats_use_extra_body(self) -> None:
        client = self._client("openai", ReasoningConfig(wire_format="openrouter_reasoning"))
        self.assertEqual(client._reasoningParams(LLMRequestOptions(effort="low")), {"extra_body": {"reasoning": {"effort": "low"}}})

    def test_anthropic_thinking_uses_budget(self) -> None:
        client = self._client("anthropic", ReasoningConfig(wire_format="anthropic_thinking", budgets={"low":2048,"medium":8192,"high":16384,"xhigh":24576}))
        self.assertEqual(client._reasoningParams(LLMRequestOptions(effort="low")), {"thinking": {"type": "enabled", "budget_tokens": 2048}})

    def test_disabled_reasoning_ignores_conversation_effort(self) -> None:
        client = self._client("openai", ReasoningConfig())
        self.assertEqual(client._reasoningParams(LLMRequestOptions(effort="high")), {})


if __name__ == "__main__":
    unittest.main()
