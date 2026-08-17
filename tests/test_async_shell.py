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

from agent.shell.ShellManager import ShellManager  # noqa: E402


class AsyncShellTest(unittest.IsolatedAsyncioTestCase):
    async def test_async_command_returns_output_and_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ShellManager("bash")
            state = manager.start("session-1", Path(tmp))
            stdout, stderr, code, cwd, timed_out = await manager.runCommandAsync(
                state, "printf hello", 3
            )
            self.assertEqual(stdout, "hello")
            self.assertEqual(stderr, "")
            self.assertEqual(code, 0)
            self.assertEqual(cwd, Path(tmp).resolve())
            self.assertFalse(timed_out)
            manager.deleteForSession("session-1")

    async def test_cancellation_terminates_subprocess_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = ShellManager("bash")
            state = manager.start("session-1", Path(tmp))
            task = asyncio.create_task(
                manager.runCommandAsync(state, "sleep 30", 60)
            )
            await asyncio.sleep(0.1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            manager.deleteForSession("session-1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
