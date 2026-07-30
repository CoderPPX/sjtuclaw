"""Tests for scheduler task status + execution history (README §7.3)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.scheduler.SchedulerManager import SchedulerManager  # noqa: E402
from agent.scheduler.SchedulerTask import SchedulerTask  # noqa: E402


class _FakeSM:
    def loadOrGet(self, sid):
        return object()  # truthy: session exists


class _FakeRT:
    def __init__(self, reply=None, exc=None):
        self.reply = reply
        self.exc = exc

    def run(self, sid, prompt):
        if self.exc:
            raise self.exc
        return self.reply

    def runUnattendedStream(self, sid, prompt, on_queued=None, on_started=None):
        if self.exc:
            raise self.exc
        if on_started:
            on_started()
        return self.reply


class _QueuedRT(_FakeRT):
    def __init__(self):
        super().__init__(reply="ok")
        self.seen = []

    def runUnattendedStream(self, sid, prompt, on_queued=None, on_started=None):
        if on_queued:
            on_queued()
            self.seen.append("queued")
        if on_started:
            on_started()
            self.seen.append("running")
        return self.reply


def _task(name="t"):
    return SchedulerTask(session_id="s1", name=name, prompt="p", cron_expression="*/5 * * * *")


class SchedulerHistoryTest(unittest.TestCase):
    def test_failed_trigger_records_status_and_history(self):
        sm = SchedulerManager(_FakeRT(exc=RuntimeError("boom")), _FakeSM())
        t = _task("t-fail")
        sm._handleTrigger(t)
        self.assertEqual(t.status, "failed")
        runs = sm.listRuns(t.task_id)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "failed")
        self.assertEqual(runs[0]["error"], "boom")
        sm.deleteTask(t.task_id)
        self.assertEqual(sm.getTask(t.task_id).status, "canceled")
        self.assertEqual(len(sm.listRuns(t.task_id)), 1)

    def test_success_trigger_records_reply(self):
        sm = SchedulerManager(_FakeRT(reply="ok"), _FakeSM())
        t = _task("t-ok")
        sm._handleTrigger(t)
        self.assertEqual(t.status, "completed")
        self.assertEqual(sm.listRuns(t.task_id)[0]["reply"], "ok")
        sm.deleteTask(t.task_id)

    def test_trigger_marks_queued_before_running_when_owner_busy(self):
        rt = _QueuedRT()
        sm = SchedulerManager(rt, _FakeSM())
        t = _task("t-queued")
        sm._handleTrigger(t)
        self.assertEqual(rt.seen, ["queued", "running"])
        self.assertEqual(t.status, "completed")

    def test_session_cleanup_removes_owned_task(self):
        sm = SchedulerManager(_FakeRT(reply="ok"), _FakeSM())
        t = _task("owned")
        sm._store.save(t)
        sm._scheduler.createTask(t)
        sm._handleTrigger(t)
        sm.deleteForSession("s1")
        self.assertIsNone(sm.getTask(t.task_id))
        self.assertEqual(sm.listRuns(t.task_id), [])

    def test_status_persists_in_toDict_roundtrip(self):
        t = _task()
        t.status = "running"
        t2 = SchedulerTask.fromDict(t.toDict())
        self.assertEqual(t2.status, "running")

    def test_disabled_task_has_disabled_status(self):
        t = SchedulerTask(session_id="s1", name="t", prompt="p", cron_expression="*/5 * * * *", enabled=False)
        self.assertEqual(t.status, "disabled")


if __name__ == "__main__":
    unittest.main()
