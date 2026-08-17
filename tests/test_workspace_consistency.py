"""Phase 0 characterization tests for owner/workspace boundaries."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.conversations.Conversation import OwnerKey  # noqa: E402
from agent.runtime.RunRegistry import RunRegistry  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402


class OwnerLockCharacterizationTest(unittest.IsolatedAsyncioTestCase):
    async def test_different_owners_have_different_locks(self) -> None:
        registry = RunRegistry()
        first = await registry._lockFor(
            registry._owner_locks,
            OwnerKey(owner_type="session", owner_id="a").lockKey,
        )
        second = await registry._lockFor(
            registry._owner_locks,
            OwnerKey(owner_type="session", owner_id="b").lockKey,
        )
        self.assertIsNot(first, second)


class WorkspaceLeaseCharacterizationTest(unittest.TestCase):
    def test_same_workspace_has_an_explicit_cross_owner_lease(self) -> None:
        """The active backend must serialize Session runs sharing a workspace."""
        source = (
            _PROJECT_ROOT / "agent" / "runtime" / "RunRegistry.py"
        ).read_text(encoding="utf-8")
        self.assertRegex(source, r"workspace[_A-Za-z]*lock|workspace[_A-Za-z]*lease")

    def test_workspace_binding_is_immutable_per_owner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = WorkspaceManager()
            first = manager.bindWorkspace("session-a", tmp)
            self.assertEqual(first.rootPath, Path(tmp).resolve())
            with self.assertRaises(Exception):
                manager.bindWorkspace("session-a", tmp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
