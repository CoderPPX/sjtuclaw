import json
from pathlib import Path

from agent.scheduler.SchedulerTask import SchedulerTask


TASKS_DIR = Path("data/tasks")


class SchedulerStoreError(Exception):
    """Raised when task persistence operations fail."""
    pass


class SchedulerStore:
    """Persistent storage for scheduled tasks."""

    def __init__(self) -> None:
        TASKS_DIR.mkdir(parents=True, exist_ok=True)

    def save(self, task: SchedulerTask) -> None:
        """Save a task to disk."""
        path = TASKS_DIR / f"{task.task_id}.json"
        try:
            path.write_text(json.dumps(task.toDict(), indent=2, ensure_ascii=False))
        except OSError as e:
            raise SchedulerStoreError(f"Failed to save task: {e}")

    def load(self, task_id: str) -> SchedulerTask | None:
        """Load a task from disk."""
        path = TASKS_DIR / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            return SchedulerTask.fromDict(data)
        except (json.JSONDecodeError, KeyError, OSError) as e:
            raise SchedulerStoreError(f"Invalid task file: {e}")

    def delete(self, task_id: str) -> None:
        """Delete a task file."""
        path = TASKS_DIR / f"{task_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError as e:
                raise SchedulerStoreError(f"Failed to delete task: {e}")

    def list(self) -> list[SchedulerTask]:
        """List all persisted tasks."""
        if not TASKS_DIR.exists():
            return []
        tasks = []
        for p in TASKS_DIR.iterdir():
            if p.suffix == ".json":
                try:
                    task = self.load(p.stem)
                    if task:
                        tasks.append(task)
                except SchedulerStoreError:
                    pass
        return sorted(tasks, key=lambda t: t.created_at)
