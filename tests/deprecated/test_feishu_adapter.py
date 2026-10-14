"""Feishu adapter offline tests: config validation, Chat mapping, card JSON,
and bot event->card-patch streaming logic (mock sender/runtime, no network)."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.feishu import FeishuConfig as FeishuConfigMod  # noqa: E402
from app.feishu.FeishuConfig import FeishuConfig, FeishuConfigError  # noqa: E402
from app.feishu.FeishuChatStore import FeishuChatStore  # noqa: E402
from app.feishu.FeishuSender import FeishuSender  # noqa: E402
from app.feishu.FeishuBot import FeishuBot  # noqa: E402
from agent.runtime.StreamEvents import (  # noqa: E402
    AssistantDeltaEvent, AssistantDoneEvent, ImageEvent, ToolCallEvent,
)
from agent.chats.Chat import Chat  # noqa: E402


class FakeChatManager:
    def __init__(self) -> None:
        self._chats: dict[str, Chat] = {}

    def new(self, title: str = "New Chat"):
        chat = Chat(title=title)
        self._chats[chat.chatId] = chat
        return chat

    def loadOrGet(self, chat_id: str):
        return self._chats.get(chat_id)

    def save(self, chat_id: str) -> bool:
        return chat_id in self._chats


class FeishuConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        self._orig_path = FeishuConfigMod.FEISHU_CONFIG_PATH
        FeishuConfigMod.FEISHU_CONFIG_PATH = Path(self._tmp) / "feishu.json"

    def tearDown(self) -> None:
        FeishuConfigMod.FEISHU_CONFIG_PATH = self._orig_path
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _write(self, data: dict) -> None:
        FeishuConfigMod.FEISHU_CONFIG_PATH.write_text(json.dumps(data), encoding="utf-8")

    def test_missing_raises(self):
        with self.assertRaises(FeishuConfigError):
            FeishuConfigMod.loadFeishuConfig()

    def test_empty_credentials_raise(self):
        self._write({"app_id": "", "app_secret": ""})
        with self.assertRaises(FeishuConfigError):
            FeishuConfigMod.loadFeishuConfig()

    def test_valid_loads_and_ignores_legacy_workspace(self):
        self._write({
            "app_id": "id123",
            "app_secret": "sec",
            "workspace_dir": "/tmp/legacy-workspace",
        })
        cfg = FeishuConfigMod.loadFeishuConfig()
        self.assertEqual(cfg.app_id, "id123")
        self.assertEqual(cfg.app_secret, "sec")
        self.assertFalse(hasattr(cfg, "workspace_dir"))


class FeishuChatStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        self.manager = FakeChatManager()

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_getOrCreate_creates_and_persists(self):
        store = FeishuChatStore(Path(self._tmp) / "chats.json")
        chat_id = store.getOrCreate(self.manager, "feishu_chat_1", "飞书会话")
        self.assertTrue(chat_id)
        self.assertIn("feishu_chat_1", store.list())
        self.assertFalse(hasattr(self.manager.loadOrGet(chat_id), "workspace_path"))

    def test_getOrCreate_reuses_existing(self):
        store = FeishuChatStore(Path(self._tmp) / "chats.json")
        chat_id_1 = store.getOrCreate(self.manager, "chat_1", "飞书会话")
        chat_id_2 = store.getOrCreate(self.manager, "chat_1", "飞书会话")
        self.assertEqual(chat_id_1, chat_id_2)

    def test_persisted_across_instances(self):
        path = Path(self._tmp) / "chats.json"
        store1 = FeishuChatStore(path)
        chat_id = store1.getOrCreate(self.manager, "chat_1", "飞书会话")
        store2 = FeishuChatStore(path)
        self.assertEqual(store2.list().get("chat_1"), chat_id)


class FeishuSenderCardJsonTest(unittest.TestCase):
    def test_card_json_structure(self):
        card = FeishuSender._cardJson("hello", streaming=True)
        self.assertEqual(card["header"]["title"]["content"], "SJTUClaw")
        self.assertEqual(card["elements"][0]["tag"], "markdown")
        self.assertIn("hello", card["elements"][0]["content"])
        self.assertIn("▌", card["elements"][0]["content"])  # streaming cursor

    def test_card_json_no_cursor_when_done(self):
        card = FeishuSender._cardJson("hello", streaming=False)
        self.assertNotIn("▌", card["elements"][0]["content"])


class FeishuBotEventTest(unittest.TestCase):
    """on_event -> card send/patch streaming, with a mock sender."""

    def _buildBot(self) -> FeishuBot:
        cfg = FeishuConfig(app_id="id", app_secret="sec")
        sender = MagicMock(spec=FeishuSender)
        sender.sendCard.return_value = "msg_id_1"
        sender.patchCard.return_value = True
        sender.sendText.return_value = True
        sender.sendImage.return_value = True
        att_idx = MagicMock()
        class _Runner:
            async def runStream(self, _owner_type, _owner_id, _text, on_event, **_kwargs):
                on_event(AssistantDeltaEvent(text="hello"))

        bot = FeishuBot(cfg, chat_manager=MagicMock(),
                        attachment_index=att_idx, sender=sender,
                        pydantic_runner=_Runner())
        return bot, sender, att_idx

    def _state(self, bot, chat_id="c1", owner_id="internal-chat-1") -> dict:
        return {"message_id": None, "buf": [], "last_patch": 0.0,
                "owner_id": owner_id, "chat_id": chat_id}

    def test_first_delta_creates_card(self):
        bot, sender, _ = self._buildBot()
        st = self._state(bot)
        bot._onEvent(AssistantDeltaEvent(text="hello "), st)
        sender.sendCard.assert_called_once()
        self.assertEqual(st["message_id"], "msg_id_1")

    def test_throttle_skips_rapid_patch(self):
        bot, sender, _ = self._buildBot()
        st = self._state(bot)
        st["last_patch"] = time.time()  # just patched
        bot._onEvent(AssistantDeltaEvent(text="more"), st)
        sender.sendCard.assert_not_called()
        sender.patchCard.assert_not_called()

    def test_assistant_done_final_patch(self):
        bot, sender, _ = self._buildBot()
        st = self._state(bot)
        st["message_id"] = "msg_id_1"
        st["buf"] = ["partial"]
        bot._onEvent(AssistantDoneEvent(text="final answer"), st)
        sender.patchCard.assert_called_once()
        # final patch has streaming=False
        args, kwargs = sender.patchCard.call_args
        self.assertFalse(args[2] if len(args) > 2 else kwargs.get("streaming", True))

    def test_no_card_falls_back_to_text(self):
        bot, sender, _ = self._buildBot()
        st = self._state(bot)
        st["buf"] = ["only text"]  # no delta created a card
        bot._flush(st, final=True)
        sender.sendText.assert_called_once_with("c1", "only text")

    def test_image_event_sends_image(self):
        bot, sender, att_idx = self._buildBot()
        att_idx.loadContent.return_value = b"\x89PNGdata"
        st = self._state(bot)
        bot._onEvent(ImageEvent(attachment_id="a1", filename="g.png", mime_type="image/png"), st)
        att_idx.loadContent.assert_called_once_with("internal-chat-1", "a1")
        sender.sendImage.assert_called_once_with("c1", b"\x89PNGdata")

    def test_message_uses_chat_runtime(self):
        bot, _, _ = self._buildBot()
        bot._chats = MagicMock()
        bot._chats.getOrCreate.return_value = "internal-chat-1"
        message = MagicMock(
            chat_id="feishu-chat-1",
            content=json.dumps({"text": "hello"}),
            message_type="text",
        )
        event = MagicMock()
        event.event.message = message

        bot._handleMessage(event)

        # The Feishu adapter now uses the shared async PydanticAI runner.
        self.assertIsNotNone(bot._pydantic_runner)

    def test_tool_call_appends_marker(self):
        bot, sender, _ = self._buildBot()
        st = self._state(bot)
        st["last_patch"] = 0.0
        bot._onEvent(ToolCallEvent(tool_call_id="t1", tool_name="read_file", arguments={}), st)
        # marker appended; first patch creates card
        sender.sendCard.assert_called_once()
        self.assertIn("🔧", "".join(st["buf"]))


if __name__ == "__main__":
    unittest.main()
