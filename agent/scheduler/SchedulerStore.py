import json
from pathlib import Path

from agent.scheduler.SchedulerTask import SchedulerTask
from agent.persistence import atomicWriteJson, readJsonFile


TASKS_DIR = Path("data/tasks")


class SchedulerStoreError(Exception):
    """Raised when task persistence operations fail."""
    pass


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
        path = self._dir / f"{task.task_id}.json"
        try:
            atomicWriteJson(path, task.toDict())
        except OSError as e:
            raise SchedulerStoreError(f"Failed to save task: {e}")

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
        if path.exists():
            try:
                path.unlink()
            except OSError as e:
                raise SchedulerStoreError(f"Failed to delete task: {e}")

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
        return sorted(tasks, key=lambda t: t.created_at)
