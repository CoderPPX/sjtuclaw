"""Phase 3 permission and async interaction tests."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
import sys
import unittest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.approval.InteractionBroker import InteractionBroker  # noqa: E402
from agent.approval.PermissionPolicy import PermissionPolicy  # noqa: E402
from agent.approval.PermissionsConfig import (  # noqa: E402
    MODE_ACCEPT_EDITS,
    MODE_FULL,
    MODE_PLAN,
    PermissionsConfig,
    Rule,
)
from agent.approval.Safety import (  # noqa: E402
    SAFETY_EXTERNAL_WRITE,
    SAFETY_READ_ONLY,
    SAFETY_WORKSPACE_WRITE,
)


class PermissionPolicyTest(unittest.TestCase):
    def test_safety_and_mode_precedence(self) -> None:
        policy = PermissionPolicy(
            PermissionsConfig(
                mode=MODE_FULL,
                deny=[Rule(tool="run_command", pattern="rm *")],
            )
        )
        self.assertEqual(
            policy.decide("current_time", {}, SAFETY_READ_ONLY).action,
            "allow",
        )
        self.assertEqual(
            policy.decide(
                "run_command", {"command": "rm -rf x"}, "shell"
            ).action,
            "deny",
        )
        self.assertEqual(
            policy.decide(
                "post", {}, SAFETY_EXTERNAL_WRITE, require_confirm=True
            ).action,
            "approval",
        )
        self.assertEqual(
            PermissionPolicy(PermissionsConfig(mode=MODE_PLAN)).decide(
                "create_file", {"path": "a"}, SAFETY_WORKSPACE_WRITE
            ).action,
            "deny",
        )
        self.assertEqual(
            PermissionPolicy(PermissionsConfig(mode=MODE_ACCEPT_EDITS)).decide(
                "create_file", {"path": "a"}, SAFETY_WORKSPACE_WRITE
            ).action,
            "allow",
        )


class InteractionBrokerTest(unittest.IsolatedAsyncioTestCase):
    async def test_resolve_wakes_waiter_and_is_owner_run_scoped(self) -> None:
        broker = InteractionBroker()
        interaction = await broker.create(
            "run-1", "approval", "call-1", {"tool_name": "write"}
        , owner_type="chat", owner_id="chat-1")
        waiting = asyncio.create_task(broker.wait(interaction.interaction_id))
        await asyncio.sleep(0)
        self.assertTrue(
            await broker.resolve(interaction.interaction_id, {"approved": True})
        )
        self.assertEqual(await waiting, {"approved": True})
        self.assertEqual(await broker.pending(), [])

    async def test_cancel_run_cancels_all_pending_interactions(self) -> None:
        broker = InteractionBroker()
        first = await broker.create("run-1", "approval", "call-1", {}, owner_type="chat", owner_id="chat-1")
        second = await broker.create("run-1", "ask_user", "call-2", {}, owner_type="chat", owner_id="chat-1")
        other = await broker.create("run-2", "approval", "call-3", {}, owner_type="chat", owner_id="chat-1")
        first_wait = asyncio.create_task(broker.wait(first.interaction_id))
        second_wait = asyncio.create_task(broker.wait(second.interaction_id))
        await asyncio.sleep(0)
        self.assertEqual(await broker.cancelRun("run-1"), 2)
        with self.assertRaises(asyncio.CancelledError):
            await first_wait
        with self.assertRaises(asyncio.CancelledError):
            await second_wait
        self.assertEqual(len(await broker.pending()), 1)
        self.assertEqual((await broker.pending())[0].interaction_id, other.interaction_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
