import logging
import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent.scheduler.Scheduler import Scheduler
from agent.scheduler.SchedulerTask import SchedulerTask
from agent.scheduler.SchedulerStore import SchedulerStore
from agent.scheduler.SchedulerRunStore import SchedulerRunStore
from agent.scheduler.CronScheduler import CronScheduler
from agent.sessions.SessionManager import SessionManager


logger = logging.getLogger(__name__)


class SchedulerManager:
    """Orchestrates scheduling: load/save tasks, start/stop scheduler.

    This is the sole entry point for all scheduling operations.
    All calls go through Scheduler (abstract interface), never CronScheduler directly.
    """

    def __init__(
        self,
        agent_runtime,
        session_manager: SessionManager,
        chat_manager=None,
        tasks_dir: "Path | None" = None,
        conversation_runner=None,
    ) -> None:
        self._store: SchedulerStore = SchedulerStore(root=tasks_dir)
        self._runs: SchedulerRunStore = SchedulerRunStore()
        # Compatibility fallback for embedders that have not migrated yet.
        # The application bootstrap always supplies conversation_runner.
        self._agent_runtime = agent_runtime
        self._session_manager: SessionManager = session_manager
        self._chat_manager = chat_manager
        self._conversation_runner = conversation_runner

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
        """Handle a scheduled task trigger (README §7.3: status + execution history)."""
        started = datetime.now(timezone.utc)
        reply, error = "", ""

        def markQueued() -> None:
            task.status = "queued"
            self._store.save(task)

        def markRunning() -> None:
            task.status = "running"
            self._store.save(task)  # reflect in-flight state in listTasks

        markRunning()
        try:
            if task.ownerType == "chat":
                if self._chat_manager is None:
                    raise RuntimeError("chat manager is not configured")
                chat = self._chat_manager.loadOrGet(task.ownerId)
                if chat is None:
                    raise RuntimeError(f"chat {task.ownerId} not found")
                logger.info(f"Running task: {task.name} in chat {task.ownerId[:8]}")
                if self._conversation_runner is not None:
                    reply = asyncio.run(self._conversation_runner.runStream(
                        "chat", task.ownerId, task.prompt,
                        allow_interactions=False,
                    )) or ""
                else:
                    reply = self._agent_runtime.runChatUnattendedStream(
                        task.ownerId,
                        task.prompt,
                        on_queued=markQueued,
                        on_started=markRunning,
                    ) or ""
            else:
                session = self._session_manager.loadOrGet(task.sessionId)
                if session is None:
                    raise RuntimeError(f"session {task.sessionId} not found")
                logger.info(f"Running task: {task.name} in session {task.sessionId[:8]}")
                if self._conversation_runner is not None:
                    reply = asyncio.run(self._conversation_runner.runStream(
                        "session", task.sessionId, task.prompt,
                        allow_interactions=False,
                    )) or ""
                else:
                    reply = self._agent_runtime.runUnattendedStream(
                        task.sessionId,
                        task.prompt,
                        on_queued=markQueued,
                        on_started=markRunning,
                    ) or ""
            task.status = "completed"
            logger.info(f"Task {task.name} completed: {reply[:100]}")
        except Exception as e:
            error = str(e)
            task.status = "failed"
            logger.error(f"Task {task.name} failed: {e}")
        finally:
            # One-shot tasks fire once and are done: disable so the list shows
            # them as inactive (DateTrigger won't re-fire anyway). Recurring
            # tasks stay enabled for the next cron tick. Preserve the terminal
            # status (completed/failed) - the enabled setter resets status to
            # "disabled", so re-assert it afterwards.
            if task.isOneShot:
                terminal = task.status
                task.enabled = False
                task.status = terminal
            # Only re-save if the task still exists (a concurrent session
            # delete could cascade-remove it mid-trigger - don't resurrect it).
            if self._store.load(task.taskId) is not None:
                self._store.save(task)
            self._runs.append(task.taskId, {
                "run_id": str(uuid.uuid4()),
                "task_id": task.taskId,
                "started_at": started.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "status": task.status,
                "reply": reply[:4000],
                "error": error,
            })

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.stop()

    def createTask(
        self,
        session_id: str,
        name: str,
        prompt: str,
        cron_expression: str | None = None,
        run_at: str | None = None,
        owner_type: str = "session",
    ) -> SchedulerTask:
        """Create a scheduled task.

        Either ``cron_expression`` (recurring, Unix cron) or ``run_at`` (one-shot,
        ISO-8601 datetime) must be provided (README §7.2: both task types).
        """
        if not cron_expression and not run_at:
            raise ValueError("Either cron_expression or run_at must be provided")
        if cron_expression and run_at:
            raise ValueError("Provide either cron_expression or run_at, not both")
        if owner_type not in ("session", "chat"):
            raise ValueError("owner_type must be 'session' or 'chat'")
        if owner_type == "chat":
            if self._chat_manager is None:
                raise ValueError("Chat tasks are not available")
            if self._chat_manager.loadOrGet(session_id) is None:
                raise ValueError(f"Chat not found: {session_id}")
        elif self._session_manager.loadOrGet(session_id) is None:
            raise ValueError(f"Session not found: {session_id}")
        task = SchedulerTask(
            session_id=session_id,
            owner_type=owner_type,
            name=name,
            prompt=prompt,
            cron_expression=cron_expression,
            run_at=run_at,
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
            task.cronExpression = cron_expression
        if enabled is not None:
            task.enabled = enabled

        self._scheduler.updateTask(task)
        self._store.save(task)
        return True

    def deleteTask(self, task_id: str) -> bool:
        task = self._store.load(task_id)
        if task is None:
            return False
        self._scheduler.deleteTask(task_id)
        # Cancellation is a state transition, not deletion. Keep the task and
        # its run history visible so users can audit what was cancelled.
        task.enabled = False
        task.status = "canceled"
        self._store.save(task)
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

    def getTask(self, task_id: str) -> SchedulerTask | None:
        """Load a single task by id (None if not found)."""
        return self._store.load(task_id)

    def nextRunTime(self, task_id: str):
        """Next scheduled fire time for a task, or None (disabled/one-shot fired)."""
        return self._scheduler.nextRunTime(task_id)

    def listRuns(self, task_id: str) -> list[dict]:
        """Return the execution history for a task (README §7.3)."""
        return self._runs.listForTask(task_id)

    def deleteForSession(self, session_id: str) -> None:
        """Delete all tasks belonging to a session (cascade on session delete)."""
        for task in self._store.list():
            if task.ownerId == session_id:
                # Session deletion is a lifecycle cascade, so unlike user
                # cancellation it removes the task and its history entirely.
                self._scheduler.deleteTask(task.taskId)
                self._store.delete(task.taskId)
                self._runs.deleteForTask(task.taskId)
