"""Tests for permission modes (Phase 2).

ask -> prompt; accept_edits -> auto-approve write but prompt shell;
plan -> auto-reject all; auto -> auto-approve all. Driven by
ApprovalManager.decide(), which applies the mode before prompting.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.approval.PermissionsConfig import (  # noqa: E402
    MODE_ASK, MODE_ACCEPT_EDITS, MODE_PLAN, MODE_FULL,
)
from agent.tools.ToolDefinition import (  # noqa: E402
    SAFETY_EXTERNAL_WRITE,
    SAFETY_SHELL,
    SAFETY_WORKSPACE_WRITE,
)


def _am() -> ApprovalManager:
    am = ApprovalManager()
    am.interactive = False  # web mode: needs-prompt decisions stay pending
    return am


class PermissionModesTest(unittest.TestCase):
    def test_default_mode_is_ask(self):
        am = _am()
        self.assertEqual(am.permissionMode, MODE_ASK)

    def test_ask_mode_needs_prompt(self):
        am = _am()
        a = am.decide("s1", "t1", "create_file", {"path": "a.txt", "content": "x"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(a.status, "pending")
        self.assertEqual(a.resolvedBy, "")

    def test_accept_edits_auto_approves_write_not_shell(self):
        am = _am()
        am.setPermissionMode(MODE_ACCEPT_EDITS)
        w = am.decide("s1", "t1", "create_file", {"path": "a.txt"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(w.status, "approved")
        self.assertEqual(w.resolvedBy, "auto:mode")
        self.assertIn("accept_edits", w.reason)
        # shell still prompts in accept_edits
        s = am.decide("s1", "t2", "run_command", {"command": "ls"}, SAFETY_SHELL)
        self.assertEqual(s.status, "pending")

    def test_plan_mode_rejects_all(self):
        am = _am()
        am.setPermissionMode(MODE_PLAN)
        w = am.decide("s1", "t1", "create_file", {"path": "a"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(w.status, "rejected")
        self.assertEqual(w.resolvedBy, "plan")
        self.assertIn("plan mode", w.reason)
        s = am.decide("s1", "t2", "run_command", {"command": "ls"}, SAFETY_SHELL)
        self.assertEqual(s.status, "rejected")
        self.assertEqual(s.resolvedBy, "plan")

    def test_full_mode_approves_all(self):
        am = _am()
        am.setPermissionMode(MODE_FULL)
        w = am.decide("s1", "t1", "create_file", {"path": "a"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(w.status, "approved")
        self.assertEqual(w.resolvedBy, "auto:mode")
        self.assertIn("full", w.reason)
        s = am.decide("s1", "t2", "run_command", {"command": "rm -rf /"}, SAFETY_SHELL)
        self.assertEqual(s.status, "approved")
        self.assertEqual(s.resolvedBy, "auto:mode")

    def test_accept_edits_does_not_auto_approve_external_write(self):
        am = _am()
        am.setPermissionMode(MODE_ACCEPT_EDITS)
        # external write (posting) still prompts: accept_edits is about local edits
        reply = am.decide("s1", "t1", "reply_shuiyuan", {"topic_id": 1, "raw": "x"}, SAFETY_EXTERNAL_WRITE)
        self.assertEqual(reply.status, "pending")
        # even low-risk external writes (like) are not auto-approved here
        like = am.decide("s1", "t2", "like_shuiyuan_post", {"post_id": 1}, SAFETY_EXTERNAL_WRITE)
        self.assertEqual(like.status, "pending")

    def test_full_mode_prompts_high_consequence_external_write(self):
        am = _am()
        am.setPermissionMode(MODE_FULL)
        # low-risk external write (like) auto-approves in full
        like = am.decide("s1", "t1", "like_shuiyuan_post", {"post_id": 1}, SAFETY_EXTERNAL_WRITE)
        self.assertEqual(like.status, "approved")
        self.assertEqual(like.resolvedBy, "auto:mode")
        # high-consequence external write (posting) keeps prompting even in full
        reply = am.decide("s1", "t2", "reply_shuiyuan", {"topic_id": 1, "raw": "x"}, SAFETY_EXTERNAL_WRITE, require_confirm=True)
        self.assertEqual(reply.status, "pending")

    def test_deny_rule_beats_full_mode(self):
        # deny is safety-first: it overrides even full mode (tested fully in
        # test_allow_rules; here just confirm ordering vs mode).
        am = _am()
        am.setPermissionMode(MODE_FULL)
        am.addDenyRule("run_command", "rm -rf *", "session")
        a = am.decide("s1", "t1", "run_command", {"command": "rm -rf /"}, SAFETY_SHELL)
        self.assertEqual(a.status, "rejected")
        self.assertEqual(a.resolvedBy, "deny")

    def test_invalid_mode_raises(self):
        am = _am()
        with self.assertRaises(ValueError):
            am.setPermissionMode("bogus")

    def test_permissions_snapshot(self):
        am = _am()
        snap = am.permissionsSnapshot()
        self.assertEqual(snap["mode"], "ask")
        self.assertIn("ask", snap["valid_modes"])
        self.assertEqual(snap["allow"], [])
        self.assertEqual(snap["deny"], [])
        # Phase 3: timeout is exposed so the UI can run a countdown.
        self.assertEqual(snap["timeout_seconds"], 300)


if __name__ == "__main__":
    unittest.main()
