from __future__ import annotations

from agent.UserMessages import LocalizedText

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

#: ``(task, slot)`` - ``slot`` identifies the scheduled fire so concurrent
#: processes can claim it once; None marks a hand-triggered run.
TriggerCallback = Callable[[SchedulerTask, str | None], None]


class CronScheduler(Scheduler):
    """Unix cron-based scheduler using APScheduler.

    Wraps APScheduler's BackgroundScheduler to provide platform-agnostic
    scheduling. All cron details are encapsulated here.
    """

    def __init__(self, trigger_callback: TriggerCallback) -> None:
        self._trigger_callback: TriggerCallback = trigger_callback
        self._scheduler: BackgroundScheduler = BackgroundScheduler()
        self._tasks: dict[str, SchedulerTask] = {}
        # Task mutations arrive from the event loop and from worker threads
        # (slash-command dispatch); APScheduler reads on its own thread.
        self._lock = threading.RLock()

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.shutdown(wait=False)

    def createTask(self, task: SchedulerTask) -> None:
        if not task.enabled:
            with self._lock:
                self._tasks[task.taskId] = task
            return

        # One-shot (run_at) -> DateTrigger; recurring -> CronTrigger.
        # README §7.2: both task types must be supported.
        if task.isOneShot:
            try:
                run_date = datetime.fromisoformat(task.runAt)
            except (ValueError, TypeError) as e:
                raise ValueError(LocalizedText('errors.scheduleInvalid', f"Invalid run_at '{task.runAt}': {e}"))
            trigger = DateTrigger(run_date=run_date)
        else:
            if not task.cronExpression:
                raise ValueError(LocalizedText('errors.scheduleRequired', "Task has neither cron_expression nor run_at"))
            try:
                trigger = CronTrigger.from_crontab(task.cronExpression)
            except Exception as e:
                raise ValueError(LocalizedText('errors.scheduleInvalid', f"Invalid cron expression '{task.cronExpression}': {e}"))

        job_id = task.taskId
        with self._lock:
            self._tasks[task.taskId] = task
            self._scheduler.add_job(
                func=self._triggerTask,
                trigger=trigger,
                id=job_id,
                args=[task],
                replace_existing=True,
            )

    def updateTask(self, task: SchedulerTask) -> None:
        # Enabled replacements are validated before add_job replaces the old job.
        # One lock across remove+add: a trigger firing in between must not see
        # a task that is neither listed nor scheduled.
        with self._lock:
            if not task.enabled:
                self.deleteTask(task.taskId)
            self.createTask(task)

    def deleteTask(self, task_id: str) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)
            try:
                self._scheduler.remove_job(task_id)
            except JobLookupError:
                pass

    def enableTask(self, task_id: str) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task:
                task.enabled = True
                self.deleteTask(task_id)
                self.createTask(task)

    def disableTask(self, task_id: str) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task:
                task.enabled = False
            try:
                self._scheduler.remove_job(task_id)
            except JobLookupError:
                pass

    def triggerTask(self, task_id: str) -> None:
        """Manually trigger a task immediately."""
        with self._lock:
            task = self._tasks.get(task_id)
        if task:
            threading.Thread(
                target=self._fire,
                args=(task, None),
                daemon=True,
            ).start()

    def listTasks(self) -> list[SchedulerTask]:
        with self._lock:
            tasks = list(self._tasks.values())
        return sorted(tasks, key=lambda t: t.createdAt)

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
        """Called by APScheduler at the fire time, on its worker thread."""
        logger.info(f"Triggering task: {task.name} ({task.taskId[:8]})")
        self._fire(task, self._fireSlot(task))

    def _fire(self, task: SchedulerTask, slot: str | None) -> None:
        """Hand one trigger to the manager, tagged with the slot that fired it.

        ``slot`` lets concurrent processes claim the same fire exactly once;
        a manual "run now" has no slot and so is never deduplicated.
        """
        self._trigger_callback(task, slot)

    @staticmethod
    def _fireSlot(task: SchedulerTask) -> str:
        """Identify the fire every process must agree on.

        A one-shot already carries its instant. A recurring job is identified by
        the cron minute it belongs to: APScheduler's default one-second misfire
        grace means a fire cannot slip into the neighbouring minute, and a
        truncated timestamp keeps the slot as coarse as the expression itself.
        """
        if task.isOneShot:
            return str(task.runAt)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        return now.isoformat()
