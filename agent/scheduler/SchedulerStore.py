import hashlib
import json
import os
from pathlib import Path
from typing import Callable
from contextlib import contextmanager
from collections.abc import Iterator

from agent.scheduler.SchedulerTask import SchedulerTask
from agent.persistence import atomicWriteJson, readJsonFile, jsonFileLock


TASKS_DIR = Path("data/tasks")

#: Fire markers kept per task. Each scheduled fire leaves one behind, so a
#: minute-granularity cron task would otherwise accumulate 1440 a day.
KEPT_FIRES = 4


class SchedulerStoreError(Exception):
    """Raised when task persistence operations fail."""
    pass


def _slotDigest(slot: str) -> str:
    """Filesystem-safe handle for a fire slot; ISO timestamps are not one."""
    return hashlib.sha1(slot.encode("utf-8")).hexdigest()[:16]


class SchedulerStore:
    """Persistent storage for scheduled tasks."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or TASKS_DIR).mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or TASKS_DIR

    def save(self, task: SchedulerTask) -> None:
        """Save a task to disk."""
        path = self._dir / f"{task.taskId}.json"
        try:
            with jsonFileLock(path):
                atomicWriteJson(path, task.toDict())
        except OSError as e:
            raise SchedulerStoreError(f"Failed to save task: {e}")

    @contextmanager
    def locked(self, task_id: str) -> Iterator[None]:
        """Serialize lifecycle changes and their associated history cleanup."""
        with jsonFileLock(self._dir / f"{task_id}.json"):
            yield

    def mutate(self, task_id: str, change: Callable[[SchedulerTask], None]) -> SchedulerTask | None:
        """Merge a change into the latest record; never recreate a deleted task."""
        path = self._dir / f"{task_id}.json"
        try:
            with self.locked(task_id):
                task = self.load(task_id)
                if task is not None:
                    change(task)
                    atomicWriteJson(path, task.toDict())
                return task
        except OSError as error:
            raise SchedulerStoreError(f"Failed to update task: {error}") from error

    def load(self, task_id: str) -> SchedulerTask | None:
        """Load a task from disk."""
        path = self._dir / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            data = readJsonFile(path)
            return SchedulerTask.fromDict(data)
        except (json.JSONDecodeError, KeyError, OSError) as e:
            raise SchedulerStoreError(f"Invalid task file: {e}")

    def delete(self, task_id: str) -> None:
        """Delete a task file."""
        path = self._dir / f"{task_id}.json"
        with self.locked(task_id):
            if path.exists():
                try:
                    path.unlink()
                except OSError as e:
                    raise SchedulerStoreError(f"Failed to delete task: {e}")
            for marker in self._fireDir.glob(f"{task_id}-*"):
                marker.unlink(missing_ok=True)

    @property
    def _fireDir(self) -> Path:
        return self._dir / "fires"

    def claimFire(self, task_id: str, slot: str) -> bool:
        """Claim one scheduled fire of ``task_id`` across every process.

        Each process runs its own scheduler over the shared ``data/tasks``, so a
        cron task would otherwise fire once per running app and duplicate its
        external side effects. ``slot`` identifies the fire - the cron minute, or
        a one-shot's scheduled instant - which makes the claim exactly as
        fine-grained as cron and needs no leader election or lease timeout.
        """
        marker = self._fireDir / f"{task_id}-{_slotDigest(slot)}"
        marker.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            return False
        self._pruneFires(task_id)
        return True

    def _pruneFires(self, task_id: str) -> None:
        """Keep only the newest markers so a per-minute task cannot grow forever."""

        def mtime(path: Path) -> float:
            try:
                return path.stat().st_mtime
            except OSError:
                return 0.0  # a peer just deleted it; any order is fine

        markers = sorted(self._fireDir.glob(f"{task_id}-*"), key=mtime, reverse=True)
        for stale in markers[KEPT_FIRES:]:
            stale.unlink(missing_ok=True)

    def list(self) -> list[SchedulerTask]:
        """List all persisted tasks."""
        if not self._dir.exists():
            return []
        tasks = []
        for p in self._dir.iterdir():
            if p.suffix == ".json":
                try:
                    task = self.load(p.stem)
                    if task:
                        tasks.append(task)
                except SchedulerStoreError:
                    pass
        return sorted(tasks, key=lambda t: t.createdAt)
