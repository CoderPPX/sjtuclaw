"""Tests for allow/deny rules (Phase 2).

Rules glob-match a per-tool signature (run_command->command, file tools->path,
select_skill->skill_name, ...). deny wins over allow and over mode. Persistent
rules are written back to config/permissions.json; session rules are in-memory.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.approval.PermissionsConfig import (  # noqa: E402
    loadPermissionsConfig, SCOPE_PERSISTENT, SCOPE_SESSION,
)
from agent.tools.ToolDefinition import SAFETY_WORKSPACE_WRITE, SAFETY_SHELL  # noqa: E402


def _am(config_path: Path | None = None) -> ApprovalManager:
    am = ApprovalManager(config_path=config_path) if config_path else ApprovalManager()
    am.interactive = False
    return am


class AllowRulesTest(unittest.TestCase):
    def test_allow_rule_auto_approves_exact_match(self):
        am = _am()
        am.addAllowRule("run_command", "git status", SCOPE_SESSION)
        a = am.decide("s1", "t1", "run_command", {"command": "git status"}, SAFETY_SHELL)
        self.assertEqual(a.status, "approved")
        self.assertEqual(a.resolvedBy, "auto:rule")
        self.assertIn("git status", a.reason)
        # non-matching command still prompts
        b = am.decide("s1", "t2", "run_command", {"command": "git push"}, SAFETY_SHELL)
        self.assertEqual(b.status, "pending")

    def test_allow_glob_pattern(self):
        am = _am()
        am.addAllowRule("run_command", "git *", SCOPE_SESSION)
        a = am.decide("s1", "t1", "run_command", {"command": "git push --force"}, SAFETY_SHELL)
        self.assertEqual(a.status, "approved")

    def test_deny_beats_allow_and_auto_mode(self):
        am = _am()
        am.setPermissionMode("full")           # would auto-approve everything
        am.addAllowRule("run_command", "*", SCOPE_SESSION)
        am.addDenyRule("run_command", "rm -rf *", SCOPE_SESSION)
        denied = am.decide("s1", "t1", "run_command", {"command": "rm -rf /"}, SAFETY_SHELL)
        self.assertEqual(denied.status, "rejected")
        self.assertEqual(denied.resolvedBy, "deny")
        allowed = am.decide("s1", "t2", "run_command", {"command": "ls"}, SAFETY_SHELL)
        self.assertEqual(allowed.status, "approved")

    def test_signature_is_per_tool(self):
        am = _am()
        am.addAllowRule("create_file", "src/*", SCOPE_SESSION)
        # create_file path matches
        a = am.decide("s1", "t1", "create_file", {"path": "src/a.py", "content": "x"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(a.status, "approved")
        # edit_file on same path -> no rule for edit_file -> prompts
        b = am.decide("s1", "t2", "edit_file",
                      {"path": "src/a.py", "old_string": "a", "new_string": "b"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(b.status, "pending")
        # select_skill signature = skill_name
        am.addAllowRule("select_skill", "course-report", SCOPE_SESSION)
        c = am.decide("s1", "t3", "select_skill",
                      {"skill_name": "course-report", "reason": "r"}, SAFETY_SHELL)
        self.assertEqual(c.status, "approved")
        # copy_attachment_to_workspace signature = target_path
        am.addAllowRule("copy_attachment_to_workspace", "inbox/*", SCOPE_SESSION)
        d = am.decide("s1", "t4", "copy_attachment_to_workspace",
                      {"attachment_id": "x", "target_path": "inbox/a.txt"}, SAFETY_WORKSPACE_WRITE)
        self.assertEqual(d.status, "approved")

    def test_persistent_rule_writes_to_config_and_reloads(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "permissions.json"
            am = _am(config_path=path)
            am.addAllowRule("run_command", "npm test", SCOPE_PERSISTENT)
            am.addDenyRule("run_command", "rm -rf *", SCOPE_PERSISTENT)
            # written to disk
            self.assertTrue(path.exists())
            data = json.loads(path.read_text())
            self.assertEqual(data["allow"], [{"tool": "run_command", "pattern": "npm test", "scope": "persistent"}])
            self.assertEqual(data["deny"], [{"tool": "run_command", "pattern": "rm -rf *", "scope": "persistent"}])
            # session rules are NOT persisted
            am.addAllowRule("run_command", "echo hi", SCOPE_SESSION)
            data2 = json.loads(path.read_text())
            self.assertEqual(len(data2["allow"]), 1)  # only the persistent one
            # reload -> persistent rule survives
            cfg = loadPermissionsConfig(path)
            self.assertEqual(len(cfg.allow), 1)
            self.assertEqual(cfg.allow[0].pattern, "npm test")
            # and a manager built from that config auto-approves npm test
            am2 = ApprovalManager(permissions_config=cfg)
            am2.interactive = False
            a = am2.decide("s1", "t1", "run_command", {"command": "npm test"}, SAFETY_SHELL)
            self.assertEqual(a.status, "approved")

    def test_invalid_rule_raises(self):
        am = _am()
        with self.assertRaises(ValueError):
            am.addAllowRule("", "x", SCOPE_SESSION)
        with self.assertRaises(ValueError):
            am.addAllowRule("run_command", "", SCOPE_SESSION)
        with self.assertRaises(ValueError):
            am.addAllowRule("run_command", "x", "bogus")

    def test_permissions_snapshot_includes_session_rules(self):
        am = _am()
        am.addAllowRule("run_command", "ls", SCOPE_SESSION)
        snap = am.permissionsSnapshot()
        self.assertEqual(len(snap["allow"]), 1)
        self.assertEqual(snap["allow"][0]["scope"], "session")


if __name__ == "__main__":
    unittest.main()
