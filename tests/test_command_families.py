"""Tests for the /memory, /compact, /skill, /exit command families.

Covers: resolve behavior (result/intent/error), session-scoped dispatch
(session_id), subcommand completion, and the Gateway /commands/dispatch with
session_id. /compact is exercised against a real CompactionManager with a fake
summarizer; /skill against the real SkillRegistry (scans skills/).
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import agent.memory.MemoryStore as MS  # noqa: E402
from agent.context.CompactionManager import CompactionManager  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.context.TokenEstimator import TokenEstimator  # noqa: E402
from agent.memory.MemoryStore import MemoryStore  # noqa: E402
from agent.scheduler.SchedulerManager import SchedulerManager  # noqa: E402
from agent.skills.SkillRegistry import SkillRegistry  # noqa: E402
from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.CompactCommands import buildCompactCommands  # noqa: E402
from app.runtime.commands.MemoryCommands import buildMemoryCommands  # noqa: E402
from app.runtime.commands.SkillCommands import buildSkillCommands  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402


# ── Fakes ────────────────────────────────────────────────────────────────────





class FakeTracker:
    def __init__(self, recs: dict) -> None:
        self.recs = recs

    def getSync(self, owner_type: str, sid: str):
        from types import SimpleNamespace
        return SimpleNamespace(skill_usage=self.recs.get(sid, []))






# ── Memory ───────────────────────────────────────────────────────────────────

class MemoryCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = MS.MEMORY_DIR
        MS.MEMORY_DIR = Path(self.tmp)
        self.store = MemoryStore()
        self.reg = CommandRegistry()
        self.reg.registerAll(buildMemoryCommands(self.store))

    def tearDown(self):
        MS.MEMORY_DIR = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_then_list_then_delete(self):
        o = self.reg.dispatch('/memory add preference "prefer Chinese replies"')
        self.assertEqual(o.kind, "result")
        line = o.result["lines"][0]
        name, mid, content = line.split("  ", 2)
        self.assertEqual(mid, self.store.list()[0].memoryId)
        self.assertEqual(name, "preference")
        self.assertEqual(content, "prefer Chinese replies")

        # IDs remain paired with the displayed record for --id operations
        o = self.reg.dispatch("/memory list")
        self.assertEqual(o.result["title"], "Memories (1)")
        self.assertIn("preference", o.result["lines"][0])
        self.assertIn(mid, o.result["lines"][0])

        # delete by name (default)
        o = self.reg.dispatch(f"/memory delete {name}")
        self.assertEqual(o.result["title"], "Memory deleted")

        o = self.reg.dispatch("/memory list")
        self.assertEqual(o.result["title"], "Memories (0)")

    def test_delete_by_id_flag(self):
        self.reg.dispatch('/memory add preference "prefer Chinese replies"')
        mid = self.reg.dispatch("/memory list").result["lines"][0].split("  ")[1]
        o = self.reg.dispatch(f"/memory delete --id {mid}")
        self.assertEqual(o.result["title"], "Memory deleted")
        self.assertEqual(self.reg.dispatch("/memory list").result["title"], "Memories (0)")

    def test_delete_ambiguous_name_errors_then_id_works(self):
        self.reg.dispatch('/memory add pref "one"')
        self.reg.dispatch('/memory add pref "two"')
        o = self.reg.dispatch("/memory delete pref")
        self.assertEqual(o.kind, "error")
        self.assertIn("Multiple", o.message)
        # --id disambiguates
        line = next(line for line in self.reg.dispatch("/memory list").result["lines"] if line.endswith("  two"))
        mid = line.split("  ")[1]
        self.assertIn(f"{mid}  two", o.message)
        self.assertEqual(self.reg.dispatch(f"/memory delete --id {mid}").kind, "result")
        self.assertEqual(self.store.list()[0].content, "one")

    def test_add_requires_name_and_content(self):
        # a single token is a name with no content -> error
        self.assertEqual(self.reg.dispatch('/memory add "only-a-name"').kind, "error")
        self.assertEqual(self.reg.dispatch("/memory add").kind, "error")

    def test_delete_unknown_errors(self):
        self.assertEqual(self.reg.dispatch("/memory delete nope").kind, "error")


# ── Compact ──────────────────────────────────────────────────────────────────



# ── Skill ────────────────────────────────────────────────────────────────────

class SkillCommandTest(unittest.TestCase):
    def setUp(self):
        self.tracker = FakeTracker({"s1": [{"skill_name": "shuiyuan-deepsearch", "source": "explicit", "user_task": "research"}]})
        self.reg = CommandRegistry()
        self.reg.registerAll(buildSkillCommands(SkillRegistry(), self.tracker))

    def test_list(self):
        o = self.reg.dispatch("/skill list")
        self.assertEqual(o.kind, "result")
        names = [l.split(" - ")[0] for l in o.result["lines"]]
        self.assertIn("shuiyuan-deepsearch", names)

    def test_show(self):
        o = self.reg.dispatch("/skill show shuiyuan-deepsearch")
        self.assertEqual(o.kind, "result")
        skill = SkillRegistry().get("shuiyuan-deepsearch")
        self.assertEqual(o.result["lines"][0], skill.display_name or skill.name)

    def test_show_preserves_nonempty_resource_counts(self):
        from types import SimpleNamespace
        skill = SimpleNamespace(display_name="Synthetic", name="synthetic", short_description="Example",
            description="", instructions="Example instructions", resources=["a", "b"], scripts=["a"],
            references=[], assets=[], checklists=["b"])
        registry = CommandRegistry()
        registry.registerAll(buildSkillCommands(SimpleNamespace(get=lambda name: skill), self.tracker))
        lines = registry.dispatch("/skill show synthetic").result["lines"]
        self.assertIn("Resources: 2 · Scripts: 1 · Checklists: 1", lines)
        self.assertFalse(any("References: 0" in line for line in lines))

    def test_show_unknown(self):
        self.assertEqual(self.reg.dispatch("/skill show nope").kind, "error")

    def test_usage_with_session(self):
        o = self.reg.dispatch("/skill usage", session_id="s1")
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["title"], "Skill usage (1)")
        self.assertIn("[explicit]", o.result["lines"][0])

    def test_usage_no_session(self):
        o = self.reg.dispatch("/skill usage", session_id=None)
        self.assertEqual(o.kind, "error")
        self.assertIn("No active session", o.message)

    def test_run_emits_intent(self):
        o = self.reg.dispatch("/skill shuiyuan-deepsearch research the topic")
        self.assertEqual(o.kind, "intent")
        self.assertEqual(o.intent.kind, "skill_run")
        self.assertEqual(o.intent.skill_name, "shuiyuan-deepsearch")
        self.assertIn("research", o.intent.task)

    def test_run_unknown_skill(self):
        self.assertEqual(self.reg.dispatch("/skill nope do something").kind, "error")

    def test_run_missing_task(self):
        self.assertEqual(self.reg.dispatch("/skill shuiyuan-deepsearch").kind, "error")


# ── Exit ─────────────────────────────────────────────────────────────────────



# ── Subcommand completion ────────────────────────────────────────────────────

class SkillCompletionTest(unittest.TestCase):
    def setUp(self):
        self.reg = CommandRegistry()
        self.reg.registerAll(buildSkillCommands(SkillRegistry(), FakeTracker({})))

    def _labels(self, r):
        return [i.label for i in r.items]

    def test_skill_space_suggests_subcommands(self):
        r = self.reg.complete("/skill ")
        labels = self._labels(r)
        self.assertIn("skill list", labels)
        self.assertIn("skill show", labels)
        self.assertIn("skill usage", labels)

    def test_skill_l_matches_list(self):
        r = self.reg.complete("/skill l")
        self.assertIn("skill list", self._labels(r))


# ── Router-level (session_id dispatch) ───────────────────────────────────────



class _AsyncCompactRunner:
    """Stands in for the PydanticAI runner's async owner operation."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.loops: list[asyncio.AbstractEventLoop] = []

    async def compactOwner(self, owner_type: str, owner_id: str) -> dict:
        self.loops.append(asyncio.get_running_loop())
        self.calls.append((owner_type, owner_id))
        return {
            "compacted": 3, "recent": 2, "summary": "s", "before_tokens": 900,
            "after_tokens": 200, "failed": False, "blocked": False,
        }


class CompactThroughTheBackendLoopTest(unittest.IsolatedAsyncioTestCase):
    """A synchronous command handler still has to run its work on one loop.

    /compact used to call asyncio.run from whatever thread dispatched it: from
    the gateway that was the backend loop itself (immediate RuntimeError), and
    from a worker thread it ran the runner's loop-affine locks on a second loop.
    """

    async def test_compact_runs_on_the_bound_loop_with_the_right_owner(self) -> None:
        runner = _AsyncCompactRunner()
        with tempfile.TemporaryDirectory() as tmp:
            manager = SchedulerManager(
                runner, None, tasks_dir=Path(tmp),
            )
            loop = asyncio.get_running_loop()
            manager.bindEventLoop(loop)
            registry = CommandRegistry()
            registry.registerAll(buildCompactCommands(
                runner, manager,
            ))

            outcome = await asyncio.to_thread(
                registry.dispatch, "/compact", "c1", "chat"
            )

            self.assertEqual(outcome.kind, "result")
            self.assertEqual(runner.calls, [("chat", "c1")])
            self.assertEqual(runner.loops, [loop])
            manager.unbindEventLoop(loop)

    async def test_blocked_compaction_is_visible_even_when_nothing_can_be_compacted(self):
        from types import SimpleNamespace
        for count in (0, 3):
            async def compact(**kwargs):
                return {"compacted": count, "recent": 2, "before_tokens": 10000,
                        "after_tokens": 9000, "failed": False, "blocked": True}
            runner = SimpleNamespace(compactOwner=compact)
            with tempfile.TemporaryDirectory() as tmp:
                manager = SchedulerManager(runner, None, tasks_dir=Path(tmp))
                loop = asyncio.get_running_loop()
                manager.bindEventLoop(loop)
                try:
                    registry = CommandRegistry()
                    registry.registerAll(buildCompactCommands(runner, manager))
                    outcome = await asyncio.to_thread(registry.dispatch, "/compact", "synthetic", "chat")
                    self.assertIn("Still above context threshold.", outcome.result["lines"])
                    self.assertEqual(outcome.result["title"], "Chat unchanged" if count == 0 else "Chat compacted")
                finally:
                    manager.unbindEventLoop(loop)

    async def test_submitting_from_the_bound_loop_refuses_instead_of_hanging(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = SchedulerManager(None, None, tasks_dir=Path(tmp))
            manager.bindEventLoop(asyncio.get_running_loop())
            with self.assertRaises(RuntimeError):
                manager.submitCoroutine(
                    _AsyncCompactRunner().compactOwner("chat", "c1"))
            manager.unbindEventLoop(asyncio.get_running_loop())


class CompactThroughTheGatewayTest(unittest.TestCase):
    # The gateway must not run synchronous command handlers on its own loop:
    # /compact hands a coroutine to that loop and blocks, which deadlocks.

    def test_compact_dispatches_through_the_endpoint(self) -> None:
        runner = _AsyncCompactRunner()
        with tempfile.TemporaryDirectory() as tmp:
            manager = SchedulerManager(
                runner, None, tasks_dir=Path(tmp),
            )
            registry = CommandRegistry()
            registry.registerAll(buildCompactCommands(
                runner, manager,
            ))
            from agent.conversations.ConversationRepository import ConversationRepository
            from agent.conversations.ConversationService import ConversationService
            repo = ConversationRepository(Path(tmp)/"db"); repo.initializeSync()
            app = createGatewayApp(ConversationService(repo,"session"), command_registry=registry,
                scheduler_manager=manager, pydantic_runner=runner, conversation_repository=repo)
            with TestClient(app, base_url="http://localhost") as client:
                body = client.post("/commands/dispatch", json={
                    "input": "/compact", "session_id": "c9", "context_type": "chat",
                }).json()
        self.assertEqual(body["kind"], "result", body.get("message"))
        self.assertEqual(runner.calls, [("chat", "c9")])


if __name__ == "__main__":
    unittest.main()
