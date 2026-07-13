"""Tests for the Gateway scheduler router + one-shot task support (README §7.5/§7.2).

Verifies the /tasks HTTP surface: create (cron + one-shot), list, filter, get,
delete, trigger, runs; and that one-shot tasks use DateTrigger and auto-disable
after firing.
"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from agent.scheduler.SchedulerManager import SchedulerManager  # noqa: E402
from agent.scheduler.SchedulerTask import SchedulerTask  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from gateway.SchedulerRouter import createSchedulerRouter  # noqa: E402


class _FakeSM:
    def loadOrGet(self, sid):
        return Session(title="t", session_id=sid)

    def save(self, sid):
        return True


class _FakeRT:
    def __init__(self):
        self.calls = []

    def run(self, sid, prompt):
        self.calls.append((sid, prompt))
        return f"reply:{prompt}"


def _client(tmpdir):
    rt = _FakeRT()
    sm = SchedulerManager(rt, _FakeSM(), tasks_dir=Path(tmpdir))
    sm.start()
    app = FastAPI()
    app.include_router(createSchedulerRouter(sm))
    return TestClient(app), sm, rt


class SchedulerRouterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()
        self.client, self.sm, self.rt = _client(self._tmp)

    def tearDown(self):
        try:
            self.sm.stop()
        except Exception:
            pass
        import shutil
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_create_recurring_task(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "daily", "prompt": "summarize",
            "cron_expression": "*/5 * * * *",
        })
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["name"], "daily")
        self.assertFalse(body["one_shot"])
        self.assertEqual(body["cron_expression"], "*/5 * * * *")
        self.assertEqual(body["status"], "waiting")
        self.assertIsNotNone(body["next_run_at"])  # scheduler running -> has next fire

    def test_create_one_shot_task(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "once", "prompt": "do thing",
            "run_at": "2099-01-01T09:00:00+00:00",
        })
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["one_shot"])
        self.assertEqual(body["run_at"], "2099-01-01T09:00:00+00:00")
        self.assertIsNone(body["cron_expression"])

    def test_create_requires_cron_or_run_at(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "x", "prompt": "x",
        })
        self.assertEqual(r.status_code, 400)

    def test_create_rejects_both_cron_and_run_at(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "x", "prompt": "x",
            "cron_expression": "*/5 * * * *", "run_at": "2099-01-01T09:00:00+00:00",
        })
        self.assertEqual(r.status_code, 400)

    def test_create_rejects_invalid_cron(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "x", "prompt": "x",
            "cron_expression": "not a cron",
        })
        self.assertEqual(r.status_code, 400)

    def test_list_and_filter_by_session(self):
        self.client.post("/tasks", json={"session_id": "s1", "name": "a", "prompt": "p", "cron_expression": "*/5 * * * *"})
        self.client.post("/tasks", json={"session_id": "s2", "name": "b", "prompt": "p", "cron_expression": "*/5 * * * *"})
        self.assertEqual(len(self.client.get("/tasks").json()), 2)
        self.assertEqual(len(self.client.get("/tasks?session_id=s1").json()), 1)
        self.assertEqual(len(self.client.get("/tasks?session_id=s2").json()), 1)
        self.assertEqual(len(self.client.get("/tasks?session_id=s3").json()), 0)

    def test_get_delete_trigger_runs(self):
        r = self.client.post("/tasks", json={"session_id": "s1", "name": "t", "prompt": "hi", "cron_expression": "*/5 * * * *"})
        tid = r.json()["task_id"]

        self.assertEqual(self.client.get(f"/tasks/{tid}").status_code, 200)
        self.assertEqual(self.client.get("/tasks/nope").status_code, 404)

        # trigger + runs
        self.assertEqual(self.client.post(f"/tasks/{tid}/trigger").status_code, 200)
        time.sleep(0.3)
        runs = self.client.get(f"/tasks/{tid}/runs").json()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "completed")
        self.assertEqual(runs[0]["reply"], "reply:hi")

        # delete + 404 after
        self.assertEqual(self.client.delete(f"/tasks/{tid}").status_code, 200)
        self.assertEqual(self.client.get(f"/tasks/{tid}").status_code, 404)
        # runs history also cleaned on delete
        self.assertEqual(self.client.get(f"/tasks/{tid}/runs").status_code, 404)

    def test_one_shot_auto_disables_after_trigger(self):
        r = self.client.post("/tasks", json={
            "session_id": "s1", "name": "once", "prompt": "do",
            "run_at": "2099-01-01T09:00:00+00:00",
        })
        tid = r.json()["task_id"]
        self.assertTrue(r.json()["enabled"])
        self.client.post(f"/tasks/{tid}/trigger")
        time.sleep(0.3)
        after = self.client.get(f"/tasks/{tid}").json()
        self.assertFalse(after["enabled"])  # auto-disabled
        self.assertEqual(after["status"], "completed")

    def test_taskdict_roundtrip_preserves_run_at(self):
        t = SchedulerTask(session_id="s1", name="n", prompt="p", run_at="2099-01-01T09:00:00+00:00")
        t2 = SchedulerTask.fromDict(t.toDict())
        self.assertTrue(t2.is_one_shot)
        self.assertEqual(t2.run_at, "2099-01-01T09:00:00+00:00")
        self.assertIsNone(t2.cron_expression)


if __name__ == "__main__":
    unittest.main()
