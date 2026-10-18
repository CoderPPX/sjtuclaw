from __future__ import annotations

import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError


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

    def test_resolve_is_configuration_only_and_never_creates_custom_client(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        context = catalog.resolve()
        self.assertFalse(hasattr(context, "client"))

    def test_output_budget_defaults_and_k_input_round_trip(self) -> None:
        data = _config()
        del data["providers"]["provider-a"]["models"]["model-a"]["max_tokens"]
        temp, catalog = self._catalog(data); self.addCleanup(temp.cleanup)
        self.assertEqual(catalog.resolve().config.max_tokens, 50000)
        updated = catalog.configDict()
        updated["providers"]["provider-a"]["models"]["model-a"]["max_tokens"] = "64K"
        catalog.replace(updated, persist=True)
        self.assertEqual(catalog.resolve().config.max_tokens, 64000)
        saved = json.loads((Path(temp.name)/"models.json").read_text())
        self.assertEqual(saved["providers"]["provider-a"]["models"]["model-a"]["max_tokens"], 64000)
        self.assertEqual(saved["providers"]["provider-b"]["models"]["model-b"]["max_tokens"], 8192)

    def test_effort_is_conversation_state_for_non_reasoning_model(self) -> None:
        temp, catalog = self._catalog(); self.addCleanup(temp.cleanup)
        context = catalog.resolve({"provider_id": "provider-b", "model_name": "model-b", "effort": "high"})
        self.assertEqual(context.selection.effort, "high")
        self.assertEqual(context.config.reasoning.wire_format, "none")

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


if __name__ == "__main__":
    unittest.main()
