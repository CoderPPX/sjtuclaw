"""Tests for the /task slash command family (name-based, owner-scoped).

Covers add (cron + one-shot), list (name/schedule, owner-scoped), delete by name
(default) and by --id, ambiguity handling, and owner-scoping (a task from
another session is invisible).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.TaskCommands import buildTaskCommands  # noqa: E402


class _FakeTask:
    def __init__(self, task_id, session_id, owner_type, name, prompt,
                 cron_expression=None, run_at=None, status="waiting"):
        self.taskId = task_id
        self.sessionId = session_id
        self.ownerType = owner_type
        self.name = name
        self.prompt = prompt
        self.cronExpression = cron_expression
        self.runAt = run_at
        self.status = status


class _FakeSchedulerManager:
    def __init__(self) -> None:
        self.tasks: dict[str, _FakeTask] = {}
        self._n = 0

    def createTask(self, session_id, name, prompt, cron_expression=None, run_at=None, owner_type="session"):
        if not cron_expression and not run_at:
            raise ValueError("Either cron_expression or run_at must be provided")
        if cron_expression and run_at:
            raise ValueError("Provide either cron_expression or run_at, not both")
        self._n += 1
        tid = f"t{self._n}"
        t = _FakeTask(tid, session_id, owner_type, name, prompt, cron_expression, run_at)
        self.tasks[tid] = t
        return t

    def listTasks(self):
        return list(self.tasks.values())

    def getTask(self, tid):
        return self.tasks.get(tid)

    def deleteTask(self, tid):
        if tid in self.tasks:
            self.tasks[tid].status = "canceled"
            return True
        return False


class TaskCommandTest(unittest.TestCase):
    def setUp(self):
        self.sm = _FakeSchedulerManager()
        self.reg = CommandRegistry()
        self.reg.registerAll(buildTaskCommands(self.sm))

    def _dispatch(self, text, session_id="s1", context_type="session"):
        return self.reg.dispatch(text, session_id=session_id, context_type=context_type)

    def test_add_then_list_then_delete_by_name(self):
        o = self._dispatch('/task add daily --cron "*/5 * * * *" run the report')
        self.assertEqual(o.kind, "result")
        line = o.result["lines"][0]
        name, tid, schedule = line.split("  ", 2)
        self.assertEqual(name, "daily")
        self.assertEqual(schedule, "*/5 * * * *")

        o = self._dispatch("/task list")
        self.assertEqual(o.result["title"], "Tasks (1)")
        self.assertIn("daily", o.result["lines"][0])
        self.assertIn(tid, o.result["lines"][0])

        # delete by name (default)
        o = self._dispatch(f"/task delete {name}")
        self.assertEqual(o.result["title"], "Task deleted")
        # task still listed with its name/schedule after cancellation
        self.assertEqual(self._dispatch("/task list").result["title"], "Tasks (1)")

    def test_add_one_shot_with_at(self):
        o = self._dispatch('/task add once --at "2026-12-25T09:00:00+08:00" remind me')
        self.assertEqual(o.kind, "result")
        self.assertIn("2026-12-25", o.result["lines"][0])

    def test_delete_by_id_flag(self):
        self._dispatch('/task add daily --cron "0 9 * * * *" run')
        tid = self._dispatch("/task list").result["lines"][0].split("  ")[1]
        o = self._dispatch(f"/task delete --id {tid}")
        self.assertEqual(o.result["title"], "Task deleted")

    def test_delete_ambiguous_name_errors_then_id_works(self):
        self._dispatch('/task add dup --cron "0 9 * * *" one')
        self._dispatch('/task add dup --cron "0 10 * * *" two')
        o = self._dispatch("/task delete dup")
        self.assertEqual(o.kind, "error")
        self.assertIn("Multiple", o.message)
        line = next(line for line in self._dispatch("/task list").result["lines"] if "0 10 * * *" in line)
        tid = line.split("  ")[1]
        self.assertIn(f"{tid}  0 10 * * *  two", o.message)
        self.assertEqual(self._dispatch(f"/task delete --id {tid}").kind, "result")
        self.assertEqual(self.sm.getTask(tid).status, "canceled")

    def test_list_is_owner_scoped(self):
        self._dispatch('/task add a --cron "0 9 * * *" run', session_id="s1")
        self._dispatch('/task add b --cron "0 9 * * *" run', session_id="s2")
        # s1 only sees its own task
        lines = self._dispatch("/task list", session_id="s1").result["lines"]
        self.assertEqual(len(lines), 1)
        self.assertIn("a", lines[0])

    def test_add_requires_schedule(self):
        self.assertEqual(self._dispatch('/task add x --cron "0 9 * * *"').kind, "error")  # no prompt
        self.assertEqual(self._dispatch('/task add x run').kind, "error")  # no --cron/--at

    def test_no_owner_errors(self):
        self.assertEqual(self._dispatch("/task list", session_id=None).kind, "error")
        self.assertEqual(self._dispatch("/task delete x", session_id=None).kind, "error")


if __name__ == "__main__":
    unittest.main()
