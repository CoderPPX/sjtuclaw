"""Phase 3 owner/workspace/cancellation coordination tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.conversations.Conversation import OwnerKey  # noqa: E402
from agent.runtime.RunRegistry import (  # noqa: E402
    ActiveRun,
    OwnerBusyError,
    RunRegistry,
    WorkspaceBusyError,
)


class _Token:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class RunRegistryTest(unittest.IsolatedAsyncioTestCase):
    async def test_different_owners_can_overlap(self) -> None:
        registry = RunRegistry()
        entered = asyncio.Event()
        release = asyncio.Event()
        active_count = 0
        max_active = 0

        async def worker(owner_id: str) -> None:
            nonlocal active_count, max_active
            async with registry.hold(
                OwnerKey(owner_type="session", owner_id=owner_id)
            ) as lease:
                active_count += 1
                max_active = max(max_active, active_count)
                lease.register(owner_id, _Token())
                entered.set()
                await release.wait()
                active_count -= 1

        first = asyncio.create_task(worker("one"))
        second = asyncio.create_task(worker("two"))
        await asyncio.wait_for(entered.wait(), timeout=1)
        await asyncio.sleep(0)
        self.assertEqual(max_active, 2)
        release.set()
        await asyncio.gather(first, second)
        self.assertEqual(registry.activeRuns(), [])

    async def test_same_owner_rejects_without_waiting(self) -> None:
        registry = RunRegistry()
        owner = OwnerKey(owner_type="session", owner_id="same")
        async with registry.hold(owner):
            with self.assertRaises(OwnerBusyError):
                async with registry.hold(owner):
                    pass

    async def test_same_workspace_rejects_without_waiting(self) -> None:
        registry = RunRegistry()
        workspace = str(Path(tempfile.gettempdir()) / "same-workspace")
        first_owner = OwnerKey(owner_type="session", owner_id="one")
        second_owner = OwnerKey(owner_type="session", owner_id="two")
        async with registry.hold(first_owner, workspace):
            with self.assertRaises(WorkspaceBusyError):
                async with registry.hold(second_owner, workspace):
                    pass

    async def test_workspace_queue_is_serial_and_different_workspace_is_parallel(self) -> None:
        registry = RunRegistry()
        workspace = str(Path(tempfile.gettempdir()) / "queue-workspace")
        other = str(Path(tempfile.gettempdir()) / "other-workspace")
        first_entered = asyncio.Event()
        release_first = asyncio.Event()
        second_entered = asyncio.Event()

        async def first() -> None:
            async with registry.hold(
                OwnerKey(owner_type="session", owner_id="one"), workspace
            ):
                first_entered.set()
                await release_first.wait()

        async def second() -> None:
            async with registry.hold(
                OwnerKey(owner_type="session", owner_id="two"), workspace, wait=True
            ):
                second_entered.set()

        async def third() -> None:
            async with registry.hold(
                OwnerKey(owner_type="session", owner_id="three"), other
            ):
                await asyncio.sleep(0)

        first_task = asyncio.create_task(first())
        await first_entered.wait()
        second_task = asyncio.create_task(second())
        third_task = asyncio.create_task(third())
        await third_task
        await asyncio.sleep(0)
        self.assertFalse(second_entered.is_set())
        release_first.set()
        await asyncio.gather(first_task, second_task)
        self.assertTrue(second_entered.is_set())

    async def test_cancel_targets_only_registered_owner(self) -> None:
        registry = RunRegistry()
        first_owner = OwnerKey(owner_type="chat", owner_id="one")
        second_owner = OwnerKey(owner_type="chat", owner_id="two")
        first_token = _Token()
        second_token = _Token()
        async with registry.hold(first_owner) as first_lease:
            async with registry.hold(second_owner) as second_lease:
                first_lease.register("run-one", first_token)
                second_lease.register("run-two", second_token)
                self.assertTrue(registry.cancel(first_owner))
                self.assertTrue(first_token.cancelled)
                self.assertFalse(second_token.cancelled)
                self.assertTrue(registry.cancelRun("run-two"))
                self.assertTrue(second_token.cancelled)

    async def test_release_on_exception_clears_active_state(self) -> None:
        registry = RunRegistry()
        owner = OwnerKey(owner_type="session", owner_id="failure")
        token = _Token()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            async with registry.hold(owner) as lease:
                lease.register("run-failure", token)
                raise RuntimeError("boom")
        self.assertEqual(registry.activeRuns(), [])
        async with registry.hold(owner):
            pass

    async def test_cancel_while_waiting_does_not_release_holder_lock(self) -> None:
        registry = RunRegistry()
        owner = OwnerKey(owner_type="session", owner_id="wait-owner")
        entered = asyncio.Event()
        release = asyncio.Event()

        async def holder() -> None:
            async with registry.hold(owner):
                entered.set()
                await release.wait()

        first = asyncio.create_task(holder())
        await entered.wait()
        waiting = asyncio.create_task(
            registry.hold(owner, wait=True).__aenter__()
        )
        await asyncio.sleep(0)
        waiting.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiting
        with self.assertRaises(OwnerBusyError):
            async with registry.hold(owner):
                pass
        release.set()
        await first

    async def test_wait_for_owner_completes_after_lease_releases(self) -> None:
        registry = RunRegistry()
        owner = OwnerKey(owner_type="chat", owner_id="wait-completion")
        entered = asyncio.Event()
        release = asyncio.Event()

        async def holder() -> None:
            async with registry.hold(owner) as lease:
                lease.register("run-completion", _Token())
                entered.set()
                await release.wait()

        task = asyncio.create_task(holder())
        await entered.wait()
        waiter = asyncio.create_task(registry.waitForOwner(owner, timeout=1))
        await asyncio.sleep(0)
        release.set()
        self.assertTrue(await waiter)
        await task


class TerminalStatusTest(unittest.TestCase):
    def test_cancel_does_not_rewrite_a_published_outcome(self) -> None:
        from agent.conversations.Conversation import OwnerKey
        handle = ActiveRun("run-1", OwnerKey(owner_type="chat", owner_id="c"), None, _Token())
        for outcome in ("completed", "failed", "cancelled", "limited"):
            handle.status = outcome
            handle.cancel()
            self.assertEqual(handle.status, outcome)
        handle.status = "running"
        handle.cancel()
        self.assertEqual(handle.status, "cancelling")


if __name__ == "__main__":
    unittest.main(verbosity=2)
