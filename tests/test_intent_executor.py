"""Tests for the server-side IntentExecutor (R4: multi-frontend command path)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.sessions.SessionManager import SessionManager  # noqa: E402
from app.runtime.commands.CommandModels import (  # noqa: E402
    DeleteSessionIntent, ListSessionsIntent, RenameSessionIntent, SwitchSessionIntent,
)
from app.runtime.commands.IntentExecutor import IntentExecutor  # noqa: E402


class IntentExecutorTest(unittest.TestCase):
    def setUp(self):
        self.sm = SessionManager()
        self.tmp = tempfile.mkdtemp()
        self.sess = self.sm.new(self.tmp, "T")
        self.sid = self.sess.session_id
        self.exe = IntentExecutor(self.sm)

    def tearDown(self):
        self.sm.delete(self.sid)  # idempotent if already deleted

    def test_canFulfill(self):
        self.assertTrue(self.exe.canFulfill("list_sessions"))
        self.assertTrue(self.exe.canFulfill("switch_session"))
        self.assertTrue(self.exe.canFulfill("rename_session"))
        self.assertTrue(self.exe.canFulfill("delete_session"))
        self.assertFalse(self.exe.canFulfill("create_session"))
        self.assertFalse(self.exe.canFulfill("skill_run"))

    def test_fulfill_list(self):
        o = self.exe.fulfill(ListSessionsIntent())
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["intent_kind"], "list_sessions")

    def test_fulfill_switch(self):
        o = self.exe.fulfill(SwitchSessionIntent(self.sid))
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["intent_kind"], "switch_session")
        self.assertEqual(o.result["session_id"], self.sid)

    def test_fulfill_switch_by_name(self):
        # /session switch <name> resolves the title to a session id.
        o = self.exe.fulfill(SwitchSessionIntent("T"))  # "T" is the session title
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["session_id"], self.sid)

    def test_fulfill_switch_unknown(self):
        self.assertEqual(self.exe.fulfill(SwitchSessionIntent("nope")).kind, "error")

    def test_fulfill_rename(self):
        o = self.exe.fulfill(RenameSessionIntent(self.sid, "Renamed-" + self.sid[:6]))
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["intent_kind"], "rename_session")

    def test_fulfill_delete(self):
        o = self.exe.fulfill(DeleteSessionIntent(self.sid))
        self.assertEqual(o.result["intent_kind"], "delete_session")
        # actually deleted
        self.assertIsNone(self.sm.loadOrGet(self.sid))


if __name__ == "__main__":
    unittest.main()
