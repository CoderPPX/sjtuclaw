from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from dataclasses import dataclass, field
import asyncio
from collections.abc import AsyncIterator
from typing import Any
from threading import Event
from pydantic_ai import CancellationToken

from agent.conversations.Conversation import OwnerKey


class RunRegistryError(RuntimeError):
    pass


class OwnerBusyError(RunRegistryError):
    pass


class WorkspaceBusyError(RunRegistryError):
    pass


class RunCapacityError(RunRegistryError):
    pass


_TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled", "limited"})


@dataclass
class ActiveRun:
    run_id: str
    owner: OwnerKey
    workspace_path: str | None
    cancellation_token: Any
    on_cancel: Any = None
    loop: asyncio.AbstractEventLoop | None = None
    status: str = "running"
    completion_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[Any] | None = None
    abort_event: Event = field(default_factory=Event)
    deadline: float | None = None
    policy: Any = None

    def cancel(self) -> None:
        # A cancel that arrives after the runner published its outcome must not
        # rewrite the terminal status (the scheduler records handle.status).
        if self.status not in _TERMINAL_RUN_STATUSES:
            self.status = "cancelling"
        self.abort_event.set()
        self.cancellation_token.cancel()
        if self.on_cancel is not None and self.loop is not None:
            self.loop.call_soon_threadsafe(self.on_cancel)


class RunLease:
    """A held owner/workspace lease and its optional active run registration."""

    def __init__(
        self,
        registry: "RunRegistry",
        owner: OwnerKey,
        owner_lock: asyncio.Lock,
        workspace_lock: asyncio.Lock | None,
        workspace_path: str | None,
        capacity: asyncio.Semaphore,
    ) -> None:
        self._registry = registry
        self.owner = owner
        self._owner_lock = owner_lock
        self._workspace_lock = workspace_lock
        self._capacity = capacity
        self.workspace_path = workspace_path
        self.active: ActiveRun | None = None
        self._released = False

    def register(
        self,
        run_id: str,
        cancellation_token: Any,
        on_cancel: Any = None,
        handle: ActiveRun | None = None,
    ) -> ActiveRun:
        if self._released:
            raise RunRegistryError("Cannot register a run on a released lease")
        if self.active is not None:
            raise RunRegistryError("A run is already registered on this lease")
        active = handle or ActiveRun(
            run_id=run_id,
            owner=self.owner,
            workspace_path=self.workspace_path,
            cancellation_token=cancellation_token,
            on_cancel=on_cancel,
            loop=asyncio.get_running_loop(),
        )
        active.workspace_path = self.workspace_path
        active.on_cancel = on_cancel
        active.loop = asyncio.get_running_loop()
        active.task = asyncio.current_task()
        active.status = "running"
        self._registry._register(active)
        self.active = active
        return active

    async def acquireWorkspace(self, path: str | None, *, wait: bool = False) -> None:
        if not path or self._workspace_lock is not None:
            return
        key = str(Path(path).expanduser().resolve())
        lock = await self._registry._lockFor(self._registry._workspace_locks, key)
        if lock.locked() and not wait:
            raise WorkspaceBusyError(f"Workspace is busy: {key}")
        await lock.acquire()
        self._workspace_lock = lock
        self.workspace_path = key

    def unregister(self) -> None:
        if self.active is not None:
            self.active.completion_event.set()
            self._registry._unregister(self.active)
            self.active = None

    async def release(self) -> None:
        if self._released:
            return
        self.unregister()
        if self._workspace_lock is not None:
            self._workspace_lock.release()
        self._owner_lock.release()
        self._capacity.release()
        self._released = True


class RunRegistry:
    """Owner serialization, workspace serialization and active cancellation.

    Locks are intentionally process-local. The application is a single
    Uvicorn worker in this migration; multi-process coordination would require
    an external lease service and is deliberately outside this boundary.
    """

    def __init__(self, max_concurrent_runs: int = 16) -> None:
        self._owner_locks: dict[str, asyncio.Lock] = {}
        self._workspace_locks: dict[str, asyncio.Lock] = {}
        self._active_by_owner: dict[str, ActiveRun] = {}
        self._active_by_run: dict[str, ActiveRun] = {}
        self._guard = asyncio.Lock()
        self._capacity = asyncio.Semaphore(max(1, int(max_concurrent_runs)))

    def createRun(self, owner: OwnerKey) -> ActiveRun:
        import uuid
        return ActiveRun(str(uuid.uuid4()), owner, None, CancellationToken(),
                         task=asyncio.current_task(), loop=asyncio.get_running_loop(), status="starting")

    def isOwnerHeld(self, owner: OwnerKey) -> bool:
        lock = self._owner_locks.get(owner.lockKey)
        return lock is not None and lock.locked()

    @asynccontextmanager
    async def ownerMutation(self, owner: OwnerKey) -> AsyncIterator[None]:
        lock = await self._lockFor(self._owner_locks, owner.lockKey)
        if lock.locked():
            raise OwnerBusyError(f"Owner is busy: {owner.lockKey}")
        await lock.acquire()
        try:
            yield
        finally:
            lock.release()

    async def _lockFor(
        self, locks: dict[str, asyncio.Lock], key: str
    ) -> asyncio.Lock:
        async with self._guard:
            lock = locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                locks[key] = lock
            return lock

    @asynccontextmanager
    async def hold(
        self,
        owner: OwnerKey,
        workspace_path: str | None = None,
        *,
        wait: bool = False,
    ) -> AsyncIterator[RunLease]:
        if self._capacity.locked() and not wait:
            raise RunCapacityError("Maximum concurrent Agent runs reached")
        await self._capacity.acquire()
        try:
            owner_lock = await self._lockFor(self._owner_locks, owner.lockKey)
        except BaseException:
            self._capacity.release()
            raise
        if owner_lock.locked() and not wait:
            self._capacity.release()
            raise OwnerBusyError(f"Owner is busy: {owner.lockKey}")
        try:
            await owner_lock.acquire()
        except BaseException:
            self._capacity.release()
            raise
        workspace_lock: asyncio.Lock | None = None
        workspace_acquired = False
        lease: RunLease | None = None
        try:
            if workspace_path:
                workspace_key = str(Path(workspace_path).expanduser().resolve())
                workspace_lock = await self._lockFor(
                    self._workspace_locks, workspace_key
                )
                if workspace_lock.locked() and not wait:
                    raise WorkspaceBusyError(
                        f"Workspace is busy: {workspace_key}"
                    )
                await workspace_lock.acquire()
                workspace_acquired = True
            lease = RunLease(
                self,
                owner,
                owner_lock,
                workspace_lock,
                workspace_path,
                self._capacity,
            )
            try:
                yield lease
            finally:
                await lease.release()
        except BaseException:
            if lease is None:
                if workspace_lock is not None and workspace_acquired:
                    workspace_lock.release()
                owner_lock.release()
                self._capacity.release()
            raise

    def _register(self, active: ActiveRun) -> None:
        owner_key = active.owner.lockKey
        if owner_key in self._active_by_owner:
            raise OwnerBusyError(f"Owner already has an active run: {owner_key}")
        if active.run_id in self._active_by_run:
            raise RunRegistryError(f"Run id already exists: {active.run_id}")
        self._active_by_owner[owner_key] = active
        self._active_by_run[active.run_id] = active

    def _unregister(self, active: ActiveRun) -> None:
        self._active_by_owner.pop(active.owner.lockKey, None)
        self._active_by_run.pop(active.run_id, None)

    def getOwner(self, owner: OwnerKey) -> ActiveRun | None:
        return self._active_by_owner.get(owner.lockKey)

    def getRun(self, run_id: str) -> ActiveRun | None:
        return self._active_by_run.get(run_id)

    def cancel(self, owner: OwnerKey) -> bool:
        active = self.getOwner(owner)
        if active is None:
            return False
        active.cancel()
        return True

    def cancelRun(self, run_id: str) -> bool:
        active = self.getRun(run_id)
        if active is None:
            return False
        active.cancel()
        return True

    def activeRuns(self) -> list[ActiveRun]:
        return list(self._active_by_run.values())

    async def waitForOwner(
        self,
        owner: OwnerKey,
        timeout: float = 10.0,
    ) -> bool:
        """Wait until an active owner run has released its persistence lease."""
        active = self.getOwner(owner)
        if active is None:
            return True
        try:
            await asyncio.wait_for(
                asyncio.shield(active.completion_event.wait()),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            return False
        return True
