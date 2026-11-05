
from agent.UserMessages import LocalizedText, errorText, messageDescriptor
import logging
import asyncio
import concurrent.futures
import threading
import time
import uuid

import anyio
from datetime import datetime, timezone
from pathlib import Path

from agent.scheduler.Scheduler import Scheduler
from agent.scheduler.SchedulerTask import SchedulerTask
from agent.scheduler.SchedulerStore import SchedulerStore
from agent.scheduler.SchedulerRunStore import SchedulerRunStore
from agent.scheduler.CronScheduler import CronScheduler
from agent.conversations.ConversationService import ConversationService
from agent.runtime.RunRegistry import ActiveRun, OwnerBusyError, WorkspaceBusyError, RunCapacityError
from agent.runtime.StreamEvents import RunActivityEvent


logger = logging.getLogger(__name__)

#: A fire waits this long for the shared Runner (owner/workspace/capacity)
#: before it is recorded as failed instead of retrying forever.
ADMISSION_WAIT_SECONDS = 900

#: A run records British "cancelled" (ConversationRunner's run status); a task
#: stores American "canceled" (deleteTask's cancellation). One spelling per
#: concept, so the task store and every guard stay single-valued.
_RUN_TO_TASK_STATUS = {"cancelled": "canceled"}


class SchedulerManager:
    """Orchestrates scheduling: load/save tasks, start/stop scheduler.

    This is the sole entry point for all scheduling operations.
    All calls go through Scheduler (abstract interface), never CronScheduler directly.
    """

    def __init__(
        self,
        conversation_runner,
        session_manager: ConversationService,
        chat_manager=None,
        tasks_dir: "Path | None" = None,
    ) -> None:
        self._store: SchedulerStore = SchedulerStore(root=tasks_dir)
        self._runs: SchedulerRunStore = SchedulerRunStore(root=tasks_dir / "runs" if tasks_dir is not None else None)
        self._session_manager: ConversationService = session_manager
        self._chat_manager = chat_manager
        self._conversation_runner = conversation_runner
        # APScheduler invokes callbacks from its worker threads. PydanticAI
        # runs must nevertheless stay on the backend's one event loop so its
        # asyncio locks, futures, HTTP clients, and InteractionBroker remain
        # loop-affine and share one RunRegistry.
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._loop_lock = threading.RLock()
        self._pending_pydantic: dict[str, SchedulerTask] = {}
        self._submitted_pydantic: set[str] = set()
        self._background: set[asyncio.Task[None]] = set()

        def on_trigger(task: SchedulerTask, slot: str | None = None) -> None:
            self._handleTrigger(task, slot)

        self._scheduler: Scheduler = CronScheduler(on_trigger)
        self._restoreTasks()

    def _restoreTasks(self) -> None:
        """Restore all persisted tasks on startup."""
        for task in self._store.list():
            try:
                if task.status in {"queued", "running"}:
                    # Nothing runs at startup, so the row is a leftover from a
                    # process that died mid-flight. The missed fire is lost like
                    # any fire while the app was off; reset instead of faking an
                    # outcome, so the UI does not show phantom activity.
                    def resetStale(current: SchedulerTask) -> None:
                        if current.status in {"queued", "running"}:
                            current.status = "waiting"
                    self._store.mutate(task.taskId, resetStale)
                    task.status = "waiting"
                    logger.warning("Reset stale scheduler task %s after restart", task.taskId[:8])
                self._scheduler.createTask(task)
            except ValueError as e:
                logger.warning(f"Failed to restore task {task.name}: {e}")

    def bindEventLoop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind Pydantic scheduled runs to the process' backend event loop.

        The method is called from FastAPI startup after the loop exists.
        Tasks that fired before startup are drained here instead of creating a
        private loop in the APScheduler worker thread.
        """
        if loop.is_closed():
            raise RuntimeError(LocalizedText('errors.scheduleInvalid', "Cannot bind SchedulerManager to a closed event loop"))
        with self._loop_lock:
            self._event_loop = loop
            pending = list(self._pending_pydantic.values())
            self._pending_pydantic.clear()
        for task in pending:
            self._submitPydantic(task)

    def unbindEventLoop(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """Stop accepting new Pydantic submissions for a closing loop."""
        with self._loop_lock:
            if loop is None or self._event_loop is loop:
                self._event_loop = None

    def submitCoroutine(self, coroutine) -> concurrent.futures.Future:
        """Submit a coroutine to the bound runtime loop from a sync thread."""
        with self._loop_lock:
            loop = self._event_loop
        if loop is None or loop.is_closed() or not loop.is_running():
            coroutine.close()
            raise RuntimeError(LocalizedText('errors.scheduleInvalid', "SchedulerManager has no running runtime event loop"))
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if current is loop:
            # The caller is about to block on this future. Waiting inside the
            # loop we submit to deadlocks it, because the coroutine could never
            # be scheduled - await it there instead.
            coroutine.close()
            raise RuntimeError(
                LocalizedText('errors.scheduleInvalid', "already on the runtime event loop; await the coroutine instead")
            )
        return asyncio.run_coroutine_threadsafe(coroutine, loop)

    def _handleTrigger(
        self, task: SchedulerTask, slot: str | None = None
    ) -> None:
        """Dispatch a scheduled task without creating a per-trigger event loop."""
        latest = self._store.load(task.taskId)
        if latest is None or latest.status in {"canceled", "disabled"} or (slot is not None and not latest.enabled):
            return
        task.__dict__.update(latest.__dict__)
        if slot is not None and not self._store.claimFire(task.taskId, slot):
            # Another process on this data directory already owns this fire.
            # Every process restores every task into its own scheduler, so
            # without this a scheduled turn - and the external writes it makes -
            # would run once per running app.
            logger.info(
                "Task %s fire %s belongs to another process",
                task.name, slot,
            )
            return
        task_id = task.taskId
        with self._loop_lock:
            if task_id in self._submitted_pydantic or task_id in self._pending_pydantic:
                logger.warning("Skipping overlapping scheduler trigger for task %s", task_id[:8])
                return
            loop = self._event_loop
            if loop is None or loop.is_closed() or not loop.is_running():
                self._pending_pydantic[task_id] = task
                def queue(current: SchedulerTask) -> None:
                    if current.status not in {"canceled", "disabled"}:
                        current.status = "queued"
                self._store.mutate(task_id, queue)
                task.status = "queued"
                logger.info("Queued scheduler task %s until the runtime loop is bound", task_id[:8])
                return
        self._submitPydantic(task, loop=loop)

    def _submitPydantic(
        self,
        task: SchedulerTask,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        task_id = task.taskId
        with self._loop_lock:
            if task_id in self._submitted_pydantic:
                return
            loop = loop or self._event_loop
            if loop is None or loop.is_closed() or not loop.is_running():
                self._pending_pydantic[task_id] = task
                return
            self._pending_pydantic.pop(task_id, None)
            self._submitted_pydantic.add(task_id)
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._runPydanticTrigger(task), loop
            )
            future.add_done_callback(
                lambda completed: self._pydanticTriggerDone(task_id, completed)
            )
        except RuntimeError:
            with self._loop_lock:
                self._submitted_pydantic.discard(task_id)
                self._pending_pydantic[task_id] = task
            self._store.mutate(task_id, lambda current: setattr(current, "status", "queued")
                if current.status not in {"canceled", "disabled"} else None)

    def _pydanticTriggerDone(
        self,
        task_id: str,
        future: concurrent.futures.Future,
    ) -> None:
        try:
            future.result()
        except Exception:
            logger.exception("Pydantic scheduler task %s failed", task_id[:8])
        finally:
            with self._loop_lock:
                self._submitted_pydantic.discard(task_id)

    async def _runPydanticTrigger(self, task: SchedulerTask) -> None:
        """Run a Pydantic task on the already-bound backend event loop."""
        started = datetime.now(timezone.utc)
        reply, error = "", ""
        record_outcome = False
        mark_running: asyncio.Task[None] | None = None
        def onEvent(event: object) -> None:
            nonlocal started, mark_running
            if isinstance(event, RunActivityEvent) and event.phase == "start":
                started = datetime.now(timezone.utc)
                task.status = "running"
                mark_running = asyncio.create_task(asyncio.to_thread(self._markStarted, task.taskId))
                self._background.add(mark_running)
                mark_running.add_done_callback(self._background.discard)

        # Busy is an admission failure, not a consumed execution. Every retry
        # reloads the latest task so cancellation, disabling, deletion and edits
        # apply while waiting for the shared Runner's owner/workspace/capacity.
        handle: ActiveRun | None = None
        admission_deadline = time.monotonic() + ADMISSION_WAIT_SECONDS
        try:
            while True:
                if not await asyncio.to_thread(self._prepareTrigger, task):
                    return
                service = self._chat_manager if task.ownerType == "chat" else self._session_manager
                if service is None or await asyncio.to_thread(service.loadOrGet, task.ownerId) is None:
                    raise RuntimeError(LocalizedText('errors.scheduleInvalid', f"{task.ownerType} {task.ownerId} not found"))
                handle = self._conversation_runner.createRun(task.ownerType, task.ownerId)
                try:
                    reply = await self._conversation_runner.runStream(
                        task.ownerType, task.ownerId, task.prompt, on_event=onEvent,
                        allow_interactions=False, run_handle=handle,
                    ) or ""
                    break
                except (OwnerBusyError, WorkspaceBusyError, RunCapacityError):
                    handle = None
                    if time.monotonic() >= admission_deadline:
                        raise RuntimeError(LocalizedText(
                            'errors.scheduleBusy',
                            f"Task could not start within {ADMISSION_WAIT_SECONDS // 60} minutes because the conversation stayed busy",
                            minutes=ADMISSION_WAIT_SECONDS // 60,
                        ))
                    await asyncio.sleep(0.25)
            if mark_running is not None:
                await mark_running
            task.status = _RUN_TO_TASK_STATUS.get(handle.status, handle.status)
            record_outcome = True
            logger.info("Task %s finished (%s)", task.name, task.status)
        except Exception as e:
            error = errorText(e,"errors.agentFailed")
            task.status = "failed"
            record_outcome = True
            logger.error(f"Task {task.name} failed: {e}")
        finally:
            # Shield the last write: a cancellation (shutdown, loop teardown)
            # must not leave the task marked "running" with no outcome row.
            with anyio.move_on_after(30, shield=True):
                if mark_running is not None:
                    try:
                        await mark_running
                    except Exception:
                        logger.exception("Failed to persist the running state of %s", task.taskId[:8])
                # Cancelled/deleted queued work has not consumed a run.
                if record_outcome:
                    await asyncio.to_thread(self._finishTrigger, task, started, reply, error,
                                           run_id=handle.run_id if handle is not None else None)

    def _prepareTrigger(self, task: SchedulerTask) -> bool:
        latest = self._store.load(task.taskId)
        if latest is None or latest.status in {"canceled", "disabled"}:
            return False
        if latest.status == "queued":
            task.__dict__.update(latest.__dict__)
            return True
        ready = False
        def mark(current: SchedulerTask) -> None:
            nonlocal ready
            if current.status not in {"canceled", "disabled"}:
                current.status = "queued"
                task.__dict__.update(current.__dict__)
                ready = True
        self._store.mutate(task.taskId, mark)
        return ready

    def _markStarted(self, task_id: str) -> None:
        def mark(current: SchedulerTask) -> None:
            if current.status not in {"canceled", "disabled"}:
                current.status = "running"
        self._store.mutate(task_id, mark)

    def _finishTrigger(
        self,
        task: SchedulerTask,
        started: datetime,
        reply: str,
        error: str,
        *,
        run_id: str | None = None,
    ) -> None:
        outcome = task.status
        record = {
            "run_id": run_id or str(uuid.uuid4()),
            "task_id": task.taskId,
            "started_at": started.isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "status": outcome,
            "reply": reply[:4000],
            **({"reply_ui":messageDescriptor(reply)} if messageDescriptor(reply) else {}),
            "error": error,
            **({"error_ui":messageDescriptor(error)} if messageDescriptor(error) else {}),
        }
        def finish(current: SchedulerTask) -> None:
            # Keep cancellation, disabling and edits made during this run.
            if current.status not in {"canceled", "disabled"}:
                if task.isOneShot and current.runAt == task.runAt:
                    current.enabled = False
                current.status = outcome
            self._runs.append(task.taskId, record)
        self._store.mutate(task.taskId, finish)

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.stop()
        self.unbindEventLoop()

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
            raise ValueError(LocalizedText('errors.scheduleRequired', "Either cron_expression or run_at must be provided"))
        if cron_expression and run_at:
            raise ValueError(LocalizedText('errors.scheduleRequired', "Provide either cron_expression or run_at, not both"))
        if owner_type not in ("session", "chat"):
            raise ValueError(LocalizedText('errors.scheduleInvalid', "owner_type must be 'session' or 'chat'"))
        if owner_type == "chat":
            if self._chat_manager is None:
                raise ValueError(LocalizedText('errors.scheduleInvalid', "Chat tasks are not available"))
            if self._chat_manager.loadOrGet(session_id) is None:
                raise ValueError(LocalizedText('errors.scheduleInvalid', f"Chat not found: {session_id}"))
        elif self._session_manager.loadOrGet(session_id) is None:
            raise ValueError(LocalizedText('errors.scheduleInvalid', f"Session not found: {session_id}"))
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
        def update(task: SchedulerTask) -> None:
            if name is not None:
                task.name = name
            if prompt is not None:
                task.prompt = prompt
            if cron_expression is not None:
                task.cronExpression = cron_expression
            if enabled is not None:
                task.enabled = enabled
            # Validate/register before publishing the candidate.
            self._scheduler.updateTask(task)
        return self._store.mutate(task_id, update) is not None

    def deleteTask(self, task_id: str) -> bool:
        # Cancellation is a state transition, not deletion. Keep the task and
        # its run history visible so users can audit what was cancelled.
        def cancel(task: SchedulerTask) -> None:
            task.enabled = False
            task.status = "canceled"
            self._scheduler.deleteTask(task_id)
        changed = self._store.mutate(task_id, cancel)
        with self._loop_lock:
            self._pending_pydantic.pop(task_id, None)
        return changed is not None

    def enableTask(self, task_id: str) -> bool:
        return self.updateTask(task_id, enabled=True)

    def disableTask(self, task_id: str) -> bool:
        changed = self.updateTask(task_id, enabled=False)
        with self._loop_lock:
            self._pending_pydantic.pop(task_id, None)
        return changed

    def triggerTask(self, task_id: str) -> bool:
        """Manually trigger a task immediately."""
        task = self._store.load(task_id)
        if task is None or task.status in {"canceled", "disabled"}:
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
