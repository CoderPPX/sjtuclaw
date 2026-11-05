"""Append-only execution history for scheduled tasks (README §7.3).

One JSONL file per task: ``data/task_runs/<task_id>.jsonl``. Each line is one
run record {run_id, task_id, started_at, finished_at, status, reply, error}.
Periodic tasks keep every run, not just the last.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent.persistence import jsonFileLock


RUNS_DIR = Path("data/task_runs")


class SchedulerRunStore:
    """Persists per-task execution history as JSONL."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or RUNS_DIR).mkdir(parents=True, exist_ok=True)

    def _path(self, task_id: str) -> Path:
        return (self._root or RUNS_DIR) / f"{task_id}.jsonl"

    def append(self, task_id: str, record: dict[str, Any]) -> None:
        """Append a run record (best-effort; a history miss never breaks a task)."""
        path = self._path(task_id)
        try:
            with jsonFileLock(path):
                with path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def listForTask(self, task_id: str) -> list[dict[str, Any]]:
        """Return all run records for a task, oldest first."""
        path = self._path(task_id)
        if not path.exists():
            return []
        records: list[dict[str, Any]] = []
        try:
            with jsonFileLock(path, exclusive=False):
                text = path.read_text(encoding="utf-8")
        except OSError:
            return []
        for line in text.splitlines():
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return records

    def deleteForTask(self, task_id: str) -> None:
        path = self._path(task_id)
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
