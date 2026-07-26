"""Tests for the blocking approval gate (README §8.5).

In web (non-interactive) mode, _executeWithApproval blocks until the user
approves/rejects via the API (or the timeout expires). Approved -> tool runs +
marked 'executed'; rejected -> tool does not run.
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
from agent.tools.Tool import Tool  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolDefinition import ToolDefinition  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402
from agent.tools.ToolResult import ToolResult  # noqa: E402


class _FakeWriteTool(Tool):
    def __init__(self) -> None:
        self.ran = False

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="fake_write", description="", safety_level="write",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tc: ToolCall) -> ToolResult:
        self.ran = True
        return ToolResult(tool_call_id=tc.tool_call_id, tool_name="fake_write", result="done")


def _makeRuntime(tool=None):
    am = ApprovalManager()
    am.interactive = False  # web/Gateway mode -> blocking
    tr = ToolRegistry()
    if tool is None:
        tool = _FakeWriteTool()
    tr.register(tool)
    te = ToolExecutor(tr)
    rt = AgentRuntime(
        session_manager=None, llm_client=None, context_builder=None,
        compaction_manager=None, tool_registry=tr, tool_executor=te,
        runtime_config=None, approval_manager=am, workspace_manager=None,
    )
    return rt, am, tool


class _HintingWriteTool(_FakeWriteTool):
    """A write tool that surfaces a code-resolved value via approvalHint."""
    def approvalHint(self, arguments: dict) -> str:
        return "threads under post #1142"


class BlockingApprovalTest(unittest.TestCase):
    def test_approve_runs_tool_and_marks_executed(self):
        rt, am, tool = _makeRuntime()
        tc = ToolCall(tool_call_id="x", tool_name="fake_write", arguments={}, session_id="s1")
        events = []

        def approver():
            while not events:
                time.sleep(0.02)
            am.approve(events[0].approval_id)

        t = threading.Thread(target=approver)
        t.start()
        result = rt._executeWithApproval("s1", tc, None, lambda e: events.append(e))
        t.join()
        self.assertFalse(result.is_error)
        self.assertTrue(tool.ran)
        self.assertEqual(am.get(events[0].approval_id).status, "executed")

    def test_reject_skips_tool(self):
        rt, am, tool = _makeRuntime()
        tc = ToolCall(tool_call_id="x", tool_name="fake_write", arguments={}, session_id="s1")
        events = []

        def rejecter():
            while not events:
                time.sleep(0.02)
            am.reject(events[0].approval_id, "no")

        t = threading.Thread(target=rejecter)
        t.start()
        result = rt._executeWithApproval("s1", tc, None, lambda e: events.append(e))
        t.join()
        self.assertTrue(result.is_error)
        self.assertFalse(tool.ran)

    def test_reject_reason_surfaces_in_result(self):
        """README §8.5: the user's rejection reason must reach the model."""
        rt, am, tool = _makeRuntime()
        tc = ToolCall(tool_call_id="x", tool_name="fake_write", arguments={}, session_id="s1")
        events = []

        def rejecter():
            while not events:
                time.sleep(0.02)
            am.reject(events[0].approval_id, "don't touch prod config")

        t = threading.Thread(target=rejecter)
        t.start()
        result = rt._executeWithApproval("s1", tc, None, lambda e: events.append(e))
        t.join()
        self.assertTrue(result.is_error)
        self.assertIn("don't touch prod config", result.result)

    def test_approval_hint_surfaces_in_event(self):
        """A tool's approvalHint (code-resolved context) reaches the approval card."""
        rt, am, tool = _makeRuntime(_HintingWriteTool())
        tc = ToolCall(tool_call_id="x", tool_name="fake_write", arguments={}, session_id="s1")
        events = []

        def rejecter():
            while not events:
                time.sleep(0.02)
            am.reject(events[0].approval_id, "no")

        t = threading.Thread(target=rejecter)
        t.start()
        rt._executeWithApproval("s1", tc, None, lambda e: events.append(e))
        t.join()
        self.assertIn("threads under post #1142", events[0].risk_hint)


if __name__ == "__main__":
    unittest.main()
