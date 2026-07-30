from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, TYPE_CHECKING
import logging
import threading

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.jobstores.base import JobLookupError

from agent.scheduler.Scheduler import Scheduler
from agent.scheduler.SchedulerTask import SchedulerTask


logger = logging.getLogger(__name__)


class CronScheduler(Scheduler):
    """Unix cron-based scheduler using APScheduler.

    Wraps APScheduler's BackgroundScheduler to provide platform-agnostic
    scheduling. All cron details are encapsulated here.
    """

    def __init__(self, trigger_callback: Callable[[SchedulerTask], None]) -> None:
        self._trigger_callback: Callable[[SchedulerTask], None] = trigger_callback
        self._scheduler: BackgroundScheduler = BackgroundScheduler()
        self._tasks: dict[str, SchedulerTask] = {}

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.shutdown(wait=False)

    def createTask(self, task: SchedulerTask) -> None:
        if not task.enabled:
            self._tasks[task.task_id] = task
            return

        # One-shot (run_at) -> DateTrigger; recurring -> CronTrigger.
        # README §7.2: both task types must be supported.
        if task.is_one_shot:
            try:
                run_date = datetime.fromisoformat(task.run_at)
            except (ValueError, TypeError) as e:
                raise ValueError(f"Invalid run_at '{task.run_at}': {e}")
            trigger = DateTrigger(run_date=run_date)
        else:
            if not task.cron_expression:
                raise ValueError("Task has neither cron_expression nor run_at")
            try:
                trigger = CronTrigger.from_crontab(task.cron_expression)
            except Exception as e:
                raise ValueError(f"Invalid cron expression '{task.cron_expression}': {e}")

        job_id = task.task_id
        self._tasks[task.task_id] = task

        self._scheduler.add_job(
            func=self._triggerTask,
            trigger=trigger,
            id=job_id,
            args=[task],
            replace_existing=True,
        )

    def updateTask(self, task: SchedulerTask) -> None:
        self.deleteTask(task.task_id)
        self.createTask(task)

    def deleteTask(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)
        try:
            self._scheduler.remove_job(task_id)
        except JobLookupError:
            pass

    def enableTask(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if task:
            task.enabled = True
            self.deleteTask(task_id)
            self.createTask(task)

    def disableTask(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if task:
            task.enabled = False
        try:
            self._scheduler.remove_job(task_id)
        except JobLookupError:
            pass

    def triggerTask(self, task_id: str) -> None:
        """Manually trigger a task immediately."""
        task = self._tasks.get(task_id)
        if task:
            threading.Thread(
                target=self._triggerTask,
                args=(task,),
                daemon=True,
            ).start()

    def listTasks(self) -> list[SchedulerTask]:
        return sorted(
            self._tasks.values(),
            key=lambda t: t.created_at,
        )

    def nextRunTime(self, task_id: str):
        """Return the next scheduled fire time for a task, or None if not scheduled."""
        try:
            job = self._scheduler.get_job(task_id)
            if job is None:
                return None
            return job.next_run_time
        except Exception:
            return None

    def _triggerTask(self, task: SchedulerTask) -> None:
        """Internal: called by APScheduler when a job triggers."""
        logger.info(f"Triggering task: {task.name} ({task.task_id[:8]})")
        self._trigger_callback(task)
