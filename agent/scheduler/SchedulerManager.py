import logging

from agent.scheduler.Scheduler import Scheduler
from agent.scheduler.SchedulerTask import SchedulerTask
from agent.scheduler.SchedulerStore import SchedulerStore
from agent.scheduler.CronScheduler import CronScheduler
from agent.runtime.AgentRuntime import AgentRuntime
from agent.sessions.SessionManager import SessionManager


logger = logging.getLogger(__name__)


class SchedulerManager:
    """Orchestrates scheduling: load/save tasks, start/stop scheduler.

    This is the sole entry point for all scheduling operations.
    All calls go through Scheduler (abstract interface), never CronScheduler directly.
    """

    def __init__(
        self,
        agent_runtime: AgentRuntime,
        session_manager: SessionManager,
    ) -> None:
        self._store: SchedulerStore = SchedulerStore()
        self._agent_runtime: AgentRuntime = agent_runtime
        self._session_manager: SessionManager = session_manager

        def on_trigger(task: SchedulerTask) -> None:
            self._handleTrigger(task)

        self._scheduler: Scheduler = CronScheduler(on_trigger)
        self._restoreTasks()

    def _restoreTasks(self) -> None:
        """Restore all persisted tasks on startup."""
        for task in self._store.list():
            try:
                self._scheduler.createTask(task)
            except ValueError as e:
                logger.warning(f"Failed to restore task {task.name}: {e}")

    def _handleTrigger(self, task: SchedulerTask) -> None:
        """Handle a scheduled task trigger."""
        try:
            # Make sure the session exists
            session = self._session_manager.switch(task.session_id)
            if session is None:
                logger.error(f"Task {task.name}: session {task.session_id} not found")
                return

            # Run through AgentRuntime (full loop with context/memory/tools)
            logger.info(f"Running task: {task.name} in session {task.session_id[:8]}")
            reply = self._agent_runtime.run(task.session_id, task.prompt)
            logger.info(f"Task {task.name} completed: {reply[:100]}")
        except Exception as e:
            logger.error(f"Task {task.name} failed: {e}")

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.stop()

    def createTask(
        self,
        session_id: str,
        name: str,
        prompt: str,
        cron_expression: str,
    ) -> SchedulerTask:
        task = SchedulerTask(
            session_id=session_id,
            name=name,
            prompt=prompt,
            cron_expression=cron_expression,
        )
        self._scheduler.createTask(task)
        self._store.save(task)
        return task

    def updateTask(
        self,
        task_id: str,
        name: str | None = None,
        prompt: str | None = None,
        cron_expression: str | None = None,
        enabled: bool | None = None,
    ) -> bool:
        task = self._store.load(task_id)
        if task is None:
            return False

        if name is not None:
            task.name = name
        if prompt is not None:
            task.prompt = prompt
        if cron_expression is not None:
            task.cron_expression = cron_expression
        if enabled is not None:
            task.enabled = enabled

        self._scheduler.updateTask(task)
        self._store.save(task)
        return True

    def deleteTask(self, task_id: str) -> bool:
        if self._store.load(task_id) is None:
            return False
        self._scheduler.deleteTask(task_id)
        self._store.delete(task_id)
        return True

    def enableTask(self, task_id: str) -> bool:
        task = self._store.load(task_id)
        if task is None:
            return False
        task.enabled = True
        self._scheduler.enableTask(task_id)
        self._store.save(task)
        return True

    def disableTask(self, task_id: str) -> bool:
        task = self._store.load(task_id)
        if task is None:
            return False
        task.enabled = False
        self._scheduler.disableTask(task_id)
        self._store.save(task)
        return True

    def triggerTask(self, task_id: str) -> bool:
        """Manually trigger a task immediately."""
        task = self._store.load(task_id)
        if task is None:
            return False
        self._scheduler.triggerTask(task_id)
        return True

    def listTasks(self) -> list[SchedulerTask]:
        return self._store.list()
