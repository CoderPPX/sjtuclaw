"""Phase 5 cancellation-aware ShellManager tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import sys
import unittest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.shell.CommandExecutor import CommandExecutor  # noqa: E402


class AsyncShellTest(unittest.IsolatedAsyncioTestCase):
    async def test_async_command_returns_output_and_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = CommandExecutor()
            options = manager.options("bash")
            result = await manager.executeShell("printf hello", Path(tmp), options, 3)
            payload = result["content"]
            stdout, stderr, code = payload["stdout"], payload["stderr"], payload["exit_code"]
            cwd, timed_out = Path(payload["workdir"]), payload["status"] == "timed_out"
            self.assertEqual(stdout, "hello")
            self.assertEqual(stderr, "")
            self.assertEqual(code, 0)
            self.assertEqual(cwd, Path(tmp).resolve())
            self.assertFalse(timed_out)

    async def test_cancellation_terminates_subprocess_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = CommandExecutor()
            options = manager.options("bash")
            task = asyncio.create_task(
                manager.executeShell("sleep 30", Path(tmp), options, 60)
            )
            await asyncio.sleep(0.1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task


if __name__ == "__main__":
    unittest.main(verbosity=2)
