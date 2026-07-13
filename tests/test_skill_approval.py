"""Tests for the autonomous-skill-use approval gate (README §9.4).

Before the model's select_skill tool loads a skill, the runtime must create an
approval and pause. Approve -> skill loads + approval marked executed; reject
-> skill NOT loaded + a tool_result with the reason; unattended (no UI) ->
skill blocked.
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.runtime.AgentRuntime import AgentRuntime  # noqa: E402
from agent.runtime.Messages import ToolResultMessage  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402


class _FakeSkillRegistry:
    """Minimal stand-in: get() returns a truthy object for known skills."""

    def get(self, name: str):
        return object() if name == "report" else None


def _makeRuntime():
    am = ApprovalManager()
    am.interactive = False  # web/Gateway mode -> blocking gate
    tr = ToolRegistry()
    te = ToolExecutor(tr)
    rt = AgentRuntime(
        session_manager=None, llm_client=None, context_builder=None,
        compaction_manager=None, tool_registry=tr, tool_executor=te,
        runtime_config=None, approval_manager=am, workspace_manager=None,
    )
    rt.setSkillRegistry(_FakeSkillRegistry())
    return rt, am


def _skillTc() -> ToolCall:
    return ToolCall(
        tool_call_id="sk1", tool_name="select_skill",
        arguments={"skill_name": "report", "reason": "draft a report"},
        session_id="s1",
    )


class SkillApprovalTest(unittest.TestCase):
    def test_approve_loads_skill_and_marks_executed(self):
        rt, am = _makeRuntime()
        session = Session(title="t")
        events: list = []

        def approver():
            while not events:
                time.sleep(0.02)
            am.approve(events[0].approval_id)

        t = threading.Thread(target=approver)
        t.start()
        rt._gateSkillUse(session, _skillTc(), session.conversation, lambda e: events.append(e))
        t.join()

        self.assertEqual(session.selected_skill, "report")
        self.assertEqual(am.get(events[0].approval_id).status, "executed")
        last = session.conversation.getMessages()[-1]
        self.assertIsInstance(last, ToolResultMessage)
        self.assertFalse(last.is_error)

    def test_reject_does_not_load_skill_and_records_reason(self):
        rt, am = _makeRuntime()
        session = Session(title="t")
        events: list = []

        def rejecter():
            while not events:
                time.sleep(0.02)
            am.reject(events[0].approval_id, "wrong skill for this task")

        t = threading.Thread(target=rejecter)
        t.start()
        rt._gateSkillUse(session, _skillTc(), session.conversation, lambda e: events.append(e))
        t.join()

        self.assertIsNone(session.selected_skill)
        last = session.conversation.getMessages()[-1]
        self.assertIsInstance(last, ToolResultMessage)
        self.assertTrue(last.is_error)
        self.assertIn("wrong skill for this task", last.content)

    def test_unattended_blocks_skill_use(self):
        """Scheduler / non-stream run: no UI -> autonomous skill use blocked."""
        rt, am = _makeRuntime()
        session = Session(title="t")
        rt._gateSkillUse(session, _skillTc(), session.conversation, None)

        self.assertIsNone(session.selected_skill)
        last = session.conversation.getMessages()[-1]
        self.assertIsInstance(last, ToolResultMessage)
        self.assertTrue(last.is_error)
        self.assertIn("unattended", last.content)


if __name__ == "__main__":
    unittest.main()
