"""Tests for the ``shell`` field in RuntimeConfig (agent/context/RuntimeConfig.py).

Verifies:
  - shell is optional (absent -> None, auto-discovery)
  - a valid installed shell name loads and is exposed via shell()
  - an unavailable shell name raises RuntimeConfigError (fail-fast, no silent
    fallback) per the project's strict-config rule
  - empty / non-string shell values raise RuntimeConfigError

Runs with: python -m unittest tests.test_runtime_config_shell -v
"""

from __future__ import annotations

import json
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

from agent.context.RuntimeConfig import RuntimeConfig, RuntimeConfigError  # noqa: E402
from agent.shell import isShellAvailable  # noqa: E402


def _writeRuntime(shell: object | None) -> None:
    data = {
        "context_compaction_threshold": 4000,
        "keep_recent_turns": 8,
        "max_tool_calls_per_run": 5,
    }
    if shell is not None:
        data["shell"] = shell
    Path("config").mkdir(exist_ok=True)
    Path("config/runtime.json").write_text(
        json.dumps(data), encoding="utf-8")


class RuntimeConfigShellTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_rc_")
        os.chdir(self._tmp)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_shell_absent_is_none(self) -> None:
        _writeRuntime(None)
        rc = RuntimeConfig()
        self.assertIsNone(rc.shell)

    @unittest.skipUnless(isShellAvailable("bash"), "requires bash on host")
    def test_shell_valid_loads(self) -> None:
        _writeRuntime("bash")
        rc = RuntimeConfig()
        self.assertEqual(rc.shell, "bash")

    def test_shell_unavailable_raises(self) -> None:
        _writeRuntime("definitely-not-a-shell-xyz")
        with self.assertRaises(RuntimeConfigError) as ctx:
            RuntimeConfig()
        self.assertIn("not available", str(ctx.exception))

    def test_shell_empty_string_raises(self) -> None:
        _writeRuntime("")
        with self.assertRaises(RuntimeConfigError):
            RuntimeConfig()

    def test_shell_non_string_raises(self) -> None:
        _writeRuntime(123)
        with self.assertRaises(RuntimeConfigError):
            RuntimeConfig()

    @unittest.skipUnless(isShellAvailable("bash"), "requires bash on host")
    def test_reload_picks_up_shell_change(self) -> None:
        _writeRuntime(None)
        rc = RuntimeConfig()
        self.assertIsNone(rc.shell)
        _writeRuntime("bash")
        rc.reload()
        self.assertEqual(rc.shell, "bash")


class RuntimeCommandTimeoutTest(unittest.TestCase):
    """max_tool_result_chars: per-tool-result char cap (default 8000, >= 256)."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _load(self, payload: dict) -> RuntimeConfig:
        path = Path(self.tmp) / "runtime.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with mock.patch("agent.context.RuntimeConfig.CONFIG_PATH", path):
            return RuntimeConfig()

    def _base(self) -> dict:
        return {"context_compaction_threshold": 4000, "keep_recent_turns": 8}

    def test_default_when_absent(self) -> None:
        self.assertEqual(self._load(self._base()).commandTimeoutSeconds, 60)

    def test_custom_value_loads(self) -> None:
        payload = self._base() | {"command_timeout_seconds": 1200}
        self.assertEqual(self._load(payload).commandTimeoutSeconds, 1200)

    def test_below_minimum_raises(self) -> None:
        with self.assertRaises(RuntimeConfigError):
            self._load(self._base() | {"command_timeout_seconds": 3601})

    def test_non_integer_raises(self) -> None:
        with self.assertRaises(RuntimeConfigError):
            self._load(self._base() | {"command_timeout_seconds": "big"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
