"""Scheduled fires must run once, not once per running process.

Every process restores every task under ``data/tasks`` into its own scheduler,
so a desktop app and a second webserver sharing a data directory would each fire
the same cron task - duplicating the agent turn and any external post it makes.
The claim lives in the filesystem because that is the only thing the two
processes genuinely share.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.scheduler.CronScheduler import CronScheduler  # noqa: E402
from agent.scheduler.SchedulerManager import SchedulerManager  # noqa: E402
from agent.scheduler.SchedulerStore import KEPT_FIRES, SchedulerStore  # noqa: E402
from agent.scheduler.SchedulerTask import SchedulerTask  # noqa: E402


def _task(name: str = "task", **kwargs) -> SchedulerTask:
    return SchedulerTask(
        session_id="s1", name=name, prompt="p",
        cron_expression="* * * * *", **kwargs,
    )


class FireClaimTest(unittest.TestCase):
    def test_the_first_claim_of_a_slot_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp))
            self.assertTrue(store.claimFire("t1", "slot-a"))
            self.assertFalse(store.claimFire("t1", "slot-a"))

    def test_a_second_process_on_the_same_directory_loses(self) -> None:
        # Two SchedulerManager instances, two stores, one data directory.
        with tempfile.TemporaryDirectory() as tmp:
            here = SchedulerStore(Path(tmp))
            peer = SchedulerStore(Path(tmp))
            claimed = [store.claimFire("t1", "slot-a") for store in (here, peer)]
            self.assertEqual(claimed, [True, False])

    def test_each_slot_is_its_own_fire(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp))
            self.assertTrue(store.claimFire("t1", "slot-a"))
            self.assertTrue(store.claimFire("t1", "slot-b"))
            self.assertTrue(store.claimFire("t2", "slot-a"))

    def test_only_the_recent_fires_are_kept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp))
            for index in range(KEPT_FIRES + 5):
                store.claimFire("t1", f"slot-{index}")
            markers = list((Path(tmp) / "fires").glob("t1-*"))
            self.assertLessEqual(len(markers), KEPT_FIRES)

    def test_deleting_a_task_drops_its_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp))
            task = _task()
            store.save(task)
            store.claimFire(task.taskId, "slot-a")
            store.delete(task.taskId)
            self.assertEqual(list((Path(tmp) / "fires").glob(f"{task.taskId}-*")), [])

    def test_markers_live_outside_the_task_files(self) -> None:
        # list() walks the task directory, so a marker must never sit in it.
        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp))
            store.save(_task())
            store.claimFire("t1", "slot-a")
            known = {task.taskId for task in store.list()}
            stray = [p for p in Path(tmp).glob("*.json") if p.stem not in known]
            self.assertEqual(stray, [])
            self.assertEqual([t.name for t in store.list()], ["task"])


class ScheduledFireCarriesItsSlotTest(unittest.TestCase):
    """The claim only exists if the fire that reaches the manager is tagged."""

    def test_a_scheduled_fire_reports_its_slot(self) -> None:
        seen: list[tuple[str, str | None]] = []
        scheduler = CronScheduler(
            lambda task, slot: seen.append((task.name, slot)))
        task = _task("job")
        scheduler._triggerTask(task)
        self.assertEqual(seen, [("job", CronScheduler._fireSlot(task))])

    def test_a_manual_fire_reports_no_slot(self) -> None:
        seen: list[str | None] = []
        done = threading.Event()

        def callback(task, slot):
            seen.append(slot)
            done.set()

        scheduler = CronScheduler(callback)
        task = _task("manual")
        scheduler._tasks[task.taskId] = task
        scheduler.triggerTask(task.taskId)
        self.assertTrue(done.wait(2), "the manual trigger never fired")
        self.assertEqual(seen, [None])


class FireSlotTest(unittest.TestCase):
    def test_recurring_slot_is_the_cron_minute(self) -> None:
        slot = CronScheduler._fireSlot(_task())
        parsed = datetime.fromisoformat(slot)
        self.assertEqual((parsed.second, parsed.microsecond), (0, 0))
        self.assertEqual(parsed.tzinfo, timezone.utc)
        # Two processes firing in the same minute agree.
        self.assertEqual(slot, CronScheduler._fireSlot(_task()))

    def test_one_shot_slot_is_its_scheduled_instant(self) -> None:
        when = "2026-09-27T18:30:00+00:00"
        task = SchedulerTask(
            session_id="s1", name="one", prompt="p", run_at=when,
        )
        self.assertEqual(CronScheduler._fireSlot(task), when)


class _RecordingLoop:
    def is_closed(self) -> bool:
        return False

    def is_running(self) -> bool:
        return True


class TriggerClaimTest(unittest.TestCase):
    def _manager(self, tmp: Path) -> SchedulerManager:
        manager = SchedulerManager(
            object(), None, tasks_dir=tmp,
        )
        manager._event_loop = _RecordingLoop()
        manager.submitted: list[str] = []
        manager._submitPydantic = lambda task, **_: manager.submitted.append(
            task.name)
        return manager

    def test_a_fire_another_process_claimed_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = self._manager(Path(tmp))
            peer = SchedulerStore(Path(tmp))
            task = _task("first")
            manager._store.save(task)
            self.assertTrue(peer.claimFire(task.taskId, "slot-a"))
            manager._handleTrigger(task, "slot-a")
            self.assertEqual(manager.submitted, [])
            manager._handleTrigger(task, "slot-b")
            self.assertEqual(manager.submitted, ["first"])

    def test_a_manual_run_now_is_never_deduplicated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = self._manager(Path(tmp))
            task = _task("manual")
            manager._store.save(task)
            manager._handleTrigger(task, None)
            manager._handleTrigger(task, None)
            self.assertEqual(manager.submitted, ["manual", "manual"])


if __name__ == "__main__":
    unittest.main()
