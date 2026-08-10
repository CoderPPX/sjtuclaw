from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.chats.Chat import Chat
from agent.chats.ChatManager import ChatManager
from agent.chats.ChatStore import ChatStore, ChatStoreError
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.ModelConfig import ModelSelection
from agent.sessions.Session import Session
from agent.sessions.SessionStore import SessionStore
from gateway.ChatRouter import createChatRouter
from gateway.ConfigRouter import ConfigRouter
from gateway.GatewayServer import createGatewayApp


def _catalog(path: Path) -> ModelCatalog:
    path.write_text(json.dumps({
        "version": 3,
        "default": {"provider_id":"p", "model_name":"m"},
        "providers": {"p": {
            "name":"Provider", "protocol":"openai_chat",
            "base_url":"https://example.invalid/v1", "api_key":"test",
            "models":{"m":{
                "max_tokens":4096,
                "capabilities":{"tools":True,"vision":False},
                "reasoning":{"wire_format":"reasoning_effort"},
            }},
        }},
    }), encoding="utf-8")
    return ModelCatalog(path)


class ModelSelectionPersistenceTest(unittest.TestCase):
    def test_chat_and_session_round_trip(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            selection = ModelSelection(provider_id="p", model_name="m", effort="high")
            chat_store = ChatStore(root / "chats")
            chat_store.save(Chat(chat_id="c", model_selection=selection))
            self.assertEqual(chat_store.load("c").modelSelection, selection)

            session_store = SessionStore(root / "sessions")
            session_store.save(Session(session_id="s", workspace_path=temp, model_selection=selection))
            self.assertEqual(session_store.load("s").modelSelection, selection)

    def test_legacy_owner_without_selection_stays_loadable(self) -> None:
        with TemporaryDirectory() as temp:
            store = ChatStore(Path(temp))
            store.save(Chat(chat_id="legacy"))
            path = Path(temp) / "legacy.json"
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw.pop("model_selection", None)
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertIsNone(store.load("legacy").modelSelection)

    def test_gateway_create_update_and_sanitized_catalog(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = _catalog(root / "models.json")
            manager = ChatManager(ChatStore(root / "chats"), model_selection_factory=lambda: catalog.defaultSelection)
            app = FastAPI()
            app.include_router(createChatRouter(manager, catalog))
            app.include_router(ConfigRouter(model_catalog=catalog).createRouter())
            client = TestClient(app)

            created = client.post("/chats", json={"title":"One"})
            self.assertEqual(created.status_code, 200)
            chat_id = created.json()["chat_id"]
            self.assertEqual(created.json()["model_selection"]["effort"], "medium")

            updated = client.patch(f"/chats/{chat_id}", json={"model_selection":{"provider_id":"p","model_name":"m","effort":"high"}})
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["model_selection"]["effort"], "high")

            invalid = client.patch(f"/chats/{chat_id}", json={"model_selection":{"provider_id":"p","model_name":"m","effort":"maximum"}})
            self.assertEqual(invalid.status_code, 422)

            public = client.get("/config/models/catalog")
            self.assertEqual(public.status_code, 200)
            self.assertNotIn("api_key", public.text)
            public_catalog = public.json()
            self.assertEqual(public_catalog["version"], 3)
            self.assertEqual(public_catalog["default"], {"provider_id": "p", "model_name": "m"})
            self.assertNotIn("name", public_catalog["providers"]["p"]["models"]["m"])
            self.assertNotIn("model_id", public_catalog["providers"]["p"]["models"]["m"])
            self.assertNotIn("efforts", public_catalog["providers"]["p"]["models"]["m"]["reasoning"])
            self.assertNotIn("default", public_catalog["providers"]["p"]["models"]["m"]["reasoning"])

            gateway = TestClient(createGatewayApp(None, None, model_catalog=catalog))
            public_alias = gateway.get("/models/catalog")
            self.assertEqual(public_alias.status_code, 200)
            self.assertNotIn("api_key", public_alias.text)

    def test_failed_metadata_write_does_not_change_live_chat(self) -> None:
        with TemporaryDirectory() as temp:
            store = ChatStore(Path(temp))
            manager = ChatManager(store)
            chat = manager.new("Before")
            before_updated_at = chat.updatedAt

            def fail_save(_chat) -> None:
                raise ChatStoreError("disk full")

            store.save = fail_save  # type: ignore[method-assign]
            with self.assertRaises(ChatStoreError):
                manager.updateMetadata(chat.chatId, title="After")
            self.assertEqual(chat.title, "Before")
            self.assertEqual(chat.updatedAt, before_updated_at)


if __name__ == "__main__":
    unittest.main()
