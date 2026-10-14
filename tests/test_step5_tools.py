"""Step 5 tool tests: current_time, list_dir, parameter validation, and the
native run tool-call budget config (README §5.4/§5.3/§5.7/§5.8).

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

from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402






class Step5ConfigTests(unittest.TestCase):
    """RuntimeConfig tests - run from the project root (no chdir)."""

    def test_per_turn_cap_default(self) -> None:
        from agent.context.RuntimeConfig import RuntimeConfig
        with mock.patch(
            "agent.context.RuntimeConfig.CONFIG_PATH",
            _PROJECT_ROOT / "config" / "runtime.example.json",
        ):
            rc = RuntimeConfig()
        self.assertEqual(rc.maxToolCallsPerRun, 64)

    def test_no_total_iteration_cap_property(self) -> None:
        # Native request/tool budgets replace the retired custom loop iteration cap.
        from agent.context.RuntimeConfig import RuntimeConfig
        with mock.patch(
            "agent.context.RuntimeConfig.CONFIG_PATH",
            _PROJECT_ROOT / "config" / "runtime.example.json",
        ):
            rc = RuntimeConfig()
        self.assertFalse(hasattr(rc, "max_tool_iterations"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
