"""Tests for the /memory, /compact, /skill, /exit command families.

Covers: resolve behavior (result/intent/error), session-scoped dispatch
(session_id), subcommand completion, and the Gateway /commands/dispatch with
session_id. /compact is exercised against a real CompactionManager with a fake
summarizer; /skill against the real SkillRegistry (scans skills/).
"""

from __future__ import annotations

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
from agent.runtime.Messages import AssistantMessage, UserMessage  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from agent.skills.SkillRegistry import SkillRegistry  # noqa: E402
from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.CompactCommands import buildCompactCommands  # noqa: E402
from app.runtime.commands.ExitCommands import buildExitCommand  # noqa: E402
from app.runtime.commands.MemoryCommands import buildMemoryCommands  # noqa: E402
from app.runtime.commands.SkillCommands import buildSkillCommands  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402


# ── Fakes ────────────────────────────────────────────────────────────────────

class FakeSummarizer:
    def summarize(self, current: str, turns) -> str:
        return f"[summary] {len(turns)} turns"


class FakeSessionManager:
    def __init__(self, sessions: dict) -> None:
        self._s = sessions
        self.saved: list[str] = []

    def switch(self, sid: str):
        return self._s.get(sid)

    def loadOrGet(self, sid: str):
        return self._s.get(sid)

    def save(self, sid: str) -> None:
        self.saved.append(sid)


class FakeTracker:
    def __init__(self, recs: dict) -> None:
        self.recs = recs

    def listForSession(self, sid: str):
        return self.recs.get(sid, [])


class FakeCompactRuntime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def compactOwner(self, owner_id: str, context_type: str) -> dict:
        self.calls.append((owner_id, context_type))
        return {
            "compacted": 4,
            "recent": 2,
            "summary": "chat summary",
            "before_tokens": 5000,
            "after_tokens": 700,
            "failed": False,
            "blocked": False,
        }


def _makeSession(msg_count: int = 8) -> Session:
    s = Session(workspace_path="/tmp")
    for i in range(msg_count):
        s.conversation.addMessage(UserMessage(content=f"u{i}"))
        s.conversation.addMessage(AssistantMessage(content=f"a{i}"))
    return s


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
        # line format: "name  id  content"
        name, mid, _ = line.split("  ", 2)
        self.assertEqual(name, "preference")
        self.assertTrue(mid)

        # list shows both name and id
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
        mid = self.reg.dispatch("/memory list").result["lines"][0].split("  ")[1]
        self.assertEqual(self.reg.dispatch(f"/memory delete --id {mid}").kind, "result")

    def test_add_requires_name_and_content(self):
        # a single token is a name with no content -> error
        self.assertEqual(self.reg.dispatch('/memory add "only-a-name"').kind, "error")
        self.assertEqual(self.reg.dispatch("/memory add").kind, "error")

    def test_delete_unknown_errors(self):
        self.assertEqual(self.reg.dispatch("/memory delete nope").kind, "error")


# ── Compact ──────────────────────────────────────────────────────────────────

class CompactCommandTest(unittest.TestCase):
    def setUp(self):
        rc = RuntimeConfig()
        rc._keep_recent_turns = 1  # recent_msg_count = 2
        self.cm = CompactionManager(FakeSummarizer(), TokenEstimator(), rc)
        self.session = _makeSession(4)  # 8 messages
        self.sm = FakeSessionManager({"s1": self.session})
        self.reg = CommandRegistry()
        self.reg.registerAll(buildCompactCommands(self.sm, self.cm))

    def test_no_session_errors(self):
        o = self.reg.dispatch("/compact", session_id=None)
        self.assertEqual(o.kind, "error")
        self.assertIn("No active session", o.message)

    def test_unknown_session_errors(self):
        o = self.reg.dispatch("/compact", session_id="nope")
        self.assertEqual(o.kind, "error")
        self.assertIn("Session not found", o.message)

    def test_compacts_and_saves(self):
        o = self.reg.dispatch("/compact", session_id="s1")
        self.assertEqual(o.kind, "result")
        self.assertGreater(o.result["title"].count("compacted"), 0)
        # 8 msgs, keep_recent=1 -> recent=2, compacted=6
        self.assertEqual(self.session.compactedUpTo, 6)
        self.assertIn("s1", self.sm.saved)
        self.assertIn("[summary]", self.session.summary.content)

    def test_short_session_no_op(self):
        short = _makeSession(1)  # 2 messages, nothing to compact
        sm = FakeSessionManager({"s2": short})
        reg = CommandRegistry()
        reg.registerAll(buildCompactCommands(sm, self.cm))
        o = reg.dispatch("/compact", session_id="s2")
        self.assertEqual(o.kind, "result")
        self.assertEqual(short.compactedUpTo, 0)

    def test_summarizer_failure_reports_error_and_preserves(self):
        from agent.providers.LLMClient import LLMError

        class FailingSummarizer:
            def summarize(self, current, turns):
                raise LLMError("rate limited")

        rc = RuntimeConfig()
        rc._keep_recent_turns = 1
        cm = CompactionManager(FailingSummarizer(), TokenEstimator(), rc)
        session = _makeSession(4)  # 8 messages -> long enough to attempt compaction
        sm = FakeSessionManager({"s3": session})
        reg = CommandRegistry()
        reg.registerAll(buildCompactCommands(sm, cm))
        o = reg.dispatch("/compact", session_id="s3")
        self.assertEqual(o.kind, "error")
        self.assertIn("Compaction failed", o.message)
        self.assertIn("rate limited", o.message)
        # §4.7: failure must not advance compacted_up_to or delete messages
        self.assertEqual(session.compactedUpTo, 0)

    def test_chat_context_routes_through_runtime_owner_lock_path(self):
        runtime = FakeCompactRuntime()
        reg = CommandRegistry()
        reg.registerAll(buildCompactCommands(
            self.sm,
            self.cm,
            chat_manager=FakeSessionManager({}),
            agent_runtime=runtime,
        ))

        outcome = reg.dispatch(
            "/compact", session_id="chat-1", context_type="chat"
        )

        self.assertEqual(outcome.kind, "result")
        self.assertEqual(outcome.result["title"], "Chat compacted")
        self.assertEqual(runtime.calls, [("chat-1", "chat")])
        self.assertIn("5000 → 700", "\n".join(outcome.result["lines"]))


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
        self.assertTrue(any("shuiyuan-deepsearch" in l for l in o.result["lines"]))

    def test_show_unknown(self):
        self.assertEqual(self.reg.dispatch("/skill show nope").kind, "error")

    def test_usage_with_session(self):
        o = self.reg.dispatch("/skill usage", session_id="s1")
        self.assertEqual(o.kind, "result")
        self.assertEqual(o.result["title"], "Skill usage (1)")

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

class ExitCommandTest(unittest.TestCase):
    def setUp(self):
        self.reg = CommandRegistry()
        self.reg.registerAll(buildExitCommand())

    def test_exit_returns_intent(self):
        # /exit emits an ExitIntent for the frontend to fulfill (CLI quits;
        # web shows a close message). It is NOT a server-side result.
        o = self.reg.dispatch("/exit")
        self.assertEqual(o.kind, "intent")
        self.assertEqual(o.intent.kind, "exit")

    def test_exit_no_side_effect(self):
        # /exit must not raise; it only emits an intent (no server action).
        o = self.reg.dispatch("/exit")
        self.assertEqual(o.kind, "intent")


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

class CommandRouterFamiliesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = MS.MEMORY_DIR
        MS.MEMORY_DIR = Path(self.tmp)
        rc = RuntimeConfig()
        rc._keep_recent_turns = 1
        cm = CompactionManager(FakeSummarizer(), TokenEstimator(), rc)
        reg = CommandRegistry()
        reg.registerAll(buildMemoryCommands(MemoryStore()))
        reg.registerAll(buildCompactCommands(FakeSessionManager({}), cm))
        reg.registerAll(buildSkillCommands(SkillRegistry(), FakeTracker({})))
        reg.registerAll(buildExitCommand())
        app = createGatewayApp(None, None, command_registry=reg)
        self.client = TestClient(app)

    def tearDown(self):
        MS.MEMORY_DIR = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_memory_list_via_router(self):
        r = self.client.post("/commands/dispatch", json={"input": "/memory list"})
        body = r.json()
        self.assertEqual(body["kind"], "result")

    def test_compact_no_session_via_router(self):
        r = self.client.post("/commands/dispatch", json={"input": "/compact", "session_id": None})
        body = r.json()
        self.assertEqual(body["kind"], "error")
        self.assertIn("No active session", body["message"])

    def test_skill_run_intent_via_router(self):
        r = self.client.post("/commands/dispatch",
                             json={"input": "/skill shuiyuan-deepsearch research a topic", "session_id": "s1"})
        body = r.json()
        self.assertEqual(body["kind"], "intent")
        self.assertEqual(body["intent"]["kind"], "skill_run")

    def test_exit_via_router(self):
        r = self.client.post("/commands/dispatch", json={"input": "/exit"})
        self.assertEqual(r.json()["kind"], "intent")
        self.assertEqual(r.json()["intent"]["kind"], "exit")


if __name__ == "__main__":
    unittest.main()
