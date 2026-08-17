import logging
import asyncio
import concurrent.futures
import threading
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
        # APScheduler invokes callbacks from its worker threads. PydanticAI
        # runs must nevertheless stay on the backend's one event loop so its
        # asyncio locks, futures, HTTP clients, and InteractionBroker remain
        # loop-affine and share one RunRegistry.
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._loop_lock = threading.RLock()
        self._pending_pydantic: dict[str, SchedulerTask] = {}
        self._submitted_pydantic: set[str] = set()
        self._standalone_loop_thread: threading.Thread | None = None
        self._owns_event_loop = False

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

    def bindEventLoop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind Pydantic scheduled runs to the process' backend event loop.

        The method is called from FastAPI/CLI startup after the loop exists.
        Tasks that fired before startup are drained here instead of creating a
        private loop in the APScheduler worker thread.
        """
        if loop.is_closed():
            raise RuntimeError("Cannot bind SchedulerManager to a closed event loop")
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

    def startStandaloneLoop(self) -> None:
        """Start a persistent loop for synchronous entry points.

        Web and Textual bind their own application loop. Feishu/Pet do not
        expose one, so they use this single owned loop for both scheduler and
        Pydantic runs instead of creating one loop per request.
        """
        with self._loop_lock:
            if self._event_loop is not None and self._event_loop.is_running():
                return
            if self._standalone_loop_thread is not None:
                return
            ready = threading.Event()

            def runLoop() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                with self._loop_lock:
                    self._event_loop = loop
                    self._owns_event_loop = True
                ready.set()
                loop.run_forever()
                loop.close()

            self._standalone_loop_thread = threading.Thread(
                target=runLoop,
                name="sjtuclaw-runtime-loop",
                daemon=True,
            )
            self._standalone_loop_thread.start()
        if not ready.wait(2):
            raise RuntimeError("Runtime event loop did not start")

    def submitCoroutine(self, coroutine) -> concurrent.futures.Future:
        """Submit a coroutine to the bound runtime loop from a sync thread."""
        with self._loop_lock:
            loop = self._event_loop
        if loop is None or loop.is_closed() or not loop.is_running():
            raise RuntimeError("SchedulerManager has no running runtime event loop")
        return asyncio.run_coroutine_threadsafe(coroutine, loop)

    def _handleTrigger(self, task: SchedulerTask) -> None:
        """Dispatch a scheduled task without creating a per-trigger event loop."""
        if self._conversation_runner is None:
            # Legacy compatibility path is synchronous by contract.
            self._handleLegacyTrigger(task)
            return

        task_id = task.taskId
        with self._loop_lock:
            if task_id in self._submitted_pydantic or task_id in self._pending_pydantic:
                logger.warning("Skipping overlapping scheduler trigger for task %s", task_id[:8])
                return
            loop = self._event_loop
            if loop is None or loop.is_closed() or not loop.is_running():
                self._pending_pydantic[task_id] = task
                task.status = "queued"
                self._store.save(task)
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
            task.status = "queued"
            self._store.save(task)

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
        await asyncio.to_thread(self._markRunning, task)
        try:
            if task.ownerType == "chat":
                if self._chat_manager is None:
                    raise RuntimeError("chat manager is not configured")
                chat = await asyncio.to_thread(
                    self._chat_manager.loadOrGet, task.ownerId
                )
                if chat is None:
                    raise RuntimeError(f"chat {task.ownerId} not found")
                logger.info(f"Running task: {task.name} in chat {task.ownerId[:8]}")
                reply = await self._conversation_runner.runStream(
                    "chat", task.ownerId, task.prompt,
                    allow_interactions=False,
                ) or ""
            else:
                session = await asyncio.to_thread(
                    self._session_manager.loadOrGet, task.sessionId
                )
                if session is None:
                    raise RuntimeError(f"session {task.sessionId} not found")
                logger.info(f"Running task: {task.name} in session {task.sessionId[:8]}")
                reply = await self._conversation_runner.runStream(
                    "session", task.sessionId, task.prompt,
                    allow_interactions=False,
                ) or ""
            task.status = "completed"
            logger.info(f"Task {task.name} completed: {reply[:100]}")
        except Exception as e:
            error = str(e)
            task.status = "failed"
            logger.error(f"Task {task.name} failed: {e}")
        finally:
            await asyncio.to_thread(
                self._finishTrigger,
                task,
                started,
                reply,
                error,
            )

    def _markRunning(self, task: SchedulerTask) -> None:
        task.status = "running"
        self._store.save(task)

    def _finishTrigger(
        self,
        task: SchedulerTask,
        started: datetime,
        reply: str,
        error: str,
    ) -> None:
        # One-shot tasks fire once and are then disabled. Preserve the terminal
        # status because SchedulerTask.enabled resets it to ``disabled``.
        if task.isOneShot:
            terminal = task.status
            task.enabled = False
            task.status = terminal
        # Do not resurrect a task deleted while its run was in flight.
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

    def _handleLegacyTrigger(self, task: SchedulerTask) -> None:
        """Run the pre-Pydantic synchronous compatibility implementation."""
        started = datetime.now(timezone.utc)
        reply, error = "", ""

        def markQueued() -> None:
            task.status = "queued"
            self._store.save(task)

        def markRunning() -> None:
            task.status = "running"
            self._store.save(task)

        markRunning()
        try:
            if task.ownerType == "chat":
                if self._chat_manager is None:
                    raise RuntimeError("chat manager is not configured")
                chat = self._chat_manager.loadOrGet(task.ownerId)
                if chat is None:
                    raise RuntimeError(f"chat {task.ownerId} not found")
                reply = self._agent_runtime.runChatUnattendedStream(
                    task.ownerId, task.prompt,
                    on_queued=markQueued, on_started=markRunning,
                ) or ""
            else:
                session = self._session_manager.loadOrGet(task.sessionId)
                if session is None:
                    raise RuntimeError(f"session {task.sessionId} not found")
                reply = self._agent_runtime.runUnattendedStream(
                    task.sessionId, task.prompt,
                    on_queued=markQueued, on_started=markRunning,
                ) or ""
            task.status = "completed"
        except Exception as e:
            error = str(e)
            task.status = "failed"
            logger.error(f"Scheduled task {task.name} failed: {e}")
        finally:
            self._finishTrigger(task, started, reply, error)

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.stop()
        with self._loop_lock:
            loop = self._event_loop if self._owns_event_loop else None
            thread = self._standalone_loop_thread if self._owns_event_loop else None
            self._event_loop = None if loop is not None else self._event_loop
            self._standalone_loop_thread = None if thread is not None else self._standalone_loop_thread
            self._owns_event_loop = False if loop is not None else self._owns_event_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)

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
