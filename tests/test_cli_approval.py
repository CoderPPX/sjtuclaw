"""Tests for the CLI (interactive) approval flow (README §8.6).

The CLI runs the ApprovalManager in interactive mode: createApproval prompts
via input() and, on reject, collects a reason (README §8.5). These tests
monkeypatch input to drive the synchronous decision without booting the full
runtime/scheduler.
"""

from __future__ import annotations

import builtins
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402


class CliApprovalTest(unittest.TestCase):
    def _make(self) -> ApprovalManager:
        am = ApprovalManager()
        am.interactive = True
        return am

    def _patchInput(self, fn):
        real = builtins.input
        builtins.input = fn
        return real

    def test_approve_sets_approved(self):
        am = self._make()
        real = self._patchInput(lambda prompt="": "y")
        try:
            a = am.createApproval("s1", "x", "run_command", {"command": "npm test"})
        finally:
            builtins.input = real
        self.assertEqual(a.status, "approved")

    def test_reject_collects_reason(self):
        am = self._make()
        answers = iter(["n", "too destructive"])
        real = self._patchInput(lambda prompt="": next(answers))
        try:
            a = am.createApproval("s1", "x", "run_command", {"command": "rm -rf /"})
        finally:
            builtins.input = real
        self.assertEqual(a.status, "rejected")
        self.assertEqual(a.reason, "too destructive")

    def test_reject_empty_reason_defaults_to_message(self):
        am = self._make()
        answers = iter(["n", ""])
        real = self._patchInput(lambda prompt="": next(answers))
        try:
            a = am.createApproval("s1", "x", "create_file", {"path": "a.txt", "content": ""})
        finally:
            builtins.input = real
        self.assertEqual(a.status, "rejected")
        self.assertEqual(a.reason, "rejected by user")

    def test_prompt_shows_command_and_skill(self):
        am = self._make()
        prompts: list[str] = []
        answers = iter(["n", "", "n", ""])  # reject + empty reason, twice

        def fake_input(prompt: str = "") -> str:
            prompts.append(prompt)
            return next(answers)

        real = self._patchInput(fake_input)
        try:
            am.createApproval("s1", "x", "run_command", {"command": "git push"})
            am.createApproval("s1", "y", "select_skill",
                              {"skill_name": "course-report", "reason": "draft report"})
        finally:
            builtins.input = real
        self.assertIn("git push", prompts[0])        # run_command prompt
        self.assertIn("course-report", prompts[2])    # select_skill prompt (prompts[1] is the reason input)


if __name__ == "__main__":
    unittest.main()
