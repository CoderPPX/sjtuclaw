"""Step 5 tool tests: current_time, list_dir, parameter validation, and the
per-turn tool-call cap config (README §5.4/§5.3/§5.7/§5.8).

Runs with: python -m unittest tests.test_step5_tools -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.ToolExecutor import ToolExecutor  # noqa: E402
from agent.tools.ToolRegistry import ToolRegistry  # noqa: E402
from agent.tools.WorkspaceTools import (  # noqa: E402
    CurrentTimeTool,
    ListDirTool,
    ReadFileTool,
)
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402


def _call(name: str, args: dict, sid: str) -> ToolCall:
    return ToolCall(tool_name=name, arguments=args, session_id=sid)


class Step5ToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_step5_")
        os.chdir(self._tmp)
        self.ws = Path(self._tmp) / "ws"
        self.ws.mkdir()
        self.sid = "s5"
        self.wm = WorkspaceManager()
        self.wm.bindWorkspace(self.sid, str(self.ws))

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_current_time(self) -> None:
        r = CurrentTimeTool().execute(_call("current_time", {}, self.sid))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("T", r.result)  # ISO 8601

    def test_list_dir_root(self) -> None:
        (self.ws / "a.txt").write_text("x")
        (self.ws / "sub").mkdir()
        r = ListDirTool(self.wm).execute(_call("list_dir", {}, self.sid))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("a.txt", r.result)
        self.assertIn("sub", r.result)
        self.assertIn("[dir]", r.result)

    def test_list_dir_subdir(self) -> None:
        (self.ws / "sub").mkdir()
        (self.ws / "sub" / "b.txt").write_text("y")
        r = ListDirTool(self.wm).execute(_call("list_dir", {"path": "sub"}, self.sid))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("b.txt", r.result)

    def test_list_dir_traversal_rejected(self) -> None:
        r = ListDirTool(self.wm).execute(_call("list_dir", {"path": "../"}, self.sid))
        self.assertTrue(r.is_error)

    def test_param_validation_missing_required(self) -> None:
        reg = ToolRegistry()
        reg.register(ReadFileTool(self.wm))
        ex = ToolExecutor(reg)
        r = ex.execute(_call("read_file", {}, self.sid))  # missing 'path'
        self.assertTrue(r.is_error)
        self.assertIn("Missing required parameter", r.result)

    def test_param_validation_wrong_type(self) -> None:
        reg = ToolRegistry()
        reg.register(ReadFileTool(self.wm))
        ex = ToolExecutor(reg)
        r = ex.execute(_call("read_file", {"path": 123}, self.sid))  # not a string
        self.assertTrue(r.is_error)
        self.assertIn("must be of type string", r.result)

    def test_param_validation_valid_passes(self) -> None:
        (self.ws / "f.txt").write_text("hello")
        reg = ToolRegistry()
        reg.register(ReadFileTool(self.wm))
        ex = ToolExecutor(reg)
        r = ex.execute(_call("read_file", {"path": "f.txt"}, self.sid))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(r.result, "hello")


class Step5ConfigTests(unittest.TestCase):
    """RuntimeConfig tests - run from the project root (no chdir)."""

    def test_per_turn_cap_default(self) -> None:
        from agent.context.RuntimeConfig import RuntimeConfig
        with mock.patch(
            "agent.context.RuntimeConfig.CONFIG_PATH",
            _PROJECT_ROOT / "config" / "runtime.example.json",
        ):
            rc = RuntimeConfig()
        self.assertEqual(rc.max_tool_calls_per_turn, 5)

    def test_no_total_iteration_cap_property(self) -> None:
        # README §5.8: the cap is per-turn, not a total iteration limit.
        from agent.context.RuntimeConfig import RuntimeConfig
        with mock.patch(
            "agent.context.RuntimeConfig.CONFIG_PATH",
            _PROJECT_ROOT / "config" / "runtime.example.json",
        ):
            rc = RuntimeConfig()
        self.assertFalse(hasattr(rc, "max_tool_iterations"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
