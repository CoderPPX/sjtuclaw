"""Feishu adapter offline tests: config validation, session mapping, card JSON,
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
from app.feishu.FeishuSessionStore import FeishuSessionStore  # noqa: E402
from app.feishu.FeishuSender import FeishuSender  # noqa: E402
from app.feishu.FeishuBot import FeishuBot  # noqa: E402
from agent.runtime.StreamEvents import (  # noqa: E402
    AssistantDeltaEvent, AssistantDoneEvent, ImageEvent, ToolCallEvent,
)
from agent.sessions.Session import Session  # noqa: E402


class FakeSessionManager:
    def __init__(self) -> None:
        self._s: dict[str, Session] = {}

    def new(self, workspace_path: str, title: str = "New Session"):
        s = Session(workspace_path=workspace_path)
        self._s[s.session_id] = s
        return s

    def loadOrGet(self, sid: str):
        return self._s.get(sid)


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

    def test_valid_loads(self):
        self._write({"app_id": "id123", "app_secret": "sec", "workspace_dir": "/tmp/ws"})
        cfg = FeishuConfigMod.loadFeishuConfig()
        self.assertEqual(cfg.app_id, "id123")
        self.assertEqual(cfg.app_secret, "sec")
        self.assertEqual(cfg.workspace_dir, "/tmp/ws")


class FeishuSessionStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        self.sm = FakeSessionManager()

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_getOrCreate_creates_and_persists(self):
        store = FeishuSessionStore(Path(self._tmp) / "sessions.json")
        sid = store.getOrCreate(self.sm, "chat_1", self._tmp, "飞书会话")
        self.assertTrue(sid)
        self.assertIn("chat_1", store.list())
        # workspace dir created
        self.assertTrue((Path(self._tmp) / "chat_1").is_dir())

    def test_getOrCreate_reuses_existing(self):
        store = FeishuSessionStore(Path(self._tmp) / "sessions.json")
        sid1 = store.getOrCreate(self.sm, "chat_1", self._tmp, "飞书会话")
        sid2 = store.getOrCreate(self.sm, "chat_1", self._tmp, "飞书会话")
        self.assertEqual(sid1, sid2)

    def test_persisted_across_instances(self):
        path = Path(self._tmp) / "sessions.json"
        store1 = FeishuSessionStore(path)
        sid = store1.getOrCreate(self.sm, "chat_1", self._tmp, "飞书会话")
        store2 = FeishuSessionStore(path)
        self.assertEqual(store2.list().get("chat_1"), sid)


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
        cfg = FeishuConfig(app_id="id", app_secret="sec", workspace_dir="/tmp/ws")
        sender = MagicMock(spec=FeishuSender)
        sender.sendCard.return_value = "msg_id_1"
        sender.patchCard.return_value = True
        sender.sendText.return_value = True
        sender.sendImage.return_value = True
        att_idx = MagicMock()
        bot = FeishuBot(cfg, runtime=MagicMock(), session_manager=MagicMock(),
                        attachment_index=att_idx, sender=sender)
        return bot, sender, att_idx

    def _state(self, bot, chat_id="c1", session_id="s1") -> dict:
        return {"message_id": None, "buf": [], "last_patch": 0.0,
                "session_id": session_id, "chat_id": chat_id}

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
        att_idx.loadContent.assert_called_once_with("s1", "a1")
        sender.sendImage.assert_called_once_with("c1", b"\x89PNGdata")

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
