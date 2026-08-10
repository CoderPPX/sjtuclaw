from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any


class RunStore:
    """Small owner-scoped JSON store for workflow status and checkpoints."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or Path("data/workflow_runs")
        self._lock = threading.RLock()

    def start(self, run_id: str, owner_id: str, owner_type: str, workflow_id: str) -> None:
        self._write(run_id, {
            "run_id": run_id, "owner_id": owner_id, "owner_type": owner_type,
            "workflow_id": workflow_id, "status": "running", "events": [],
            "created_at": self._now(),
        })

    def event(self, run_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            value = self.get(run_id) or {"run_id": run_id, "events": []}
            value.setdefault("events", []).append(self._jsonSafe(event))
            value["updated_at"] = self._now()
            self._writeUnlocked(run_id, value)

    def finish(self, run_id: str, status: str, result: Any = None, error: str = "") -> None:
        with self._lock:
            value = self.get(run_id) or {"run_id": run_id, "events": []}
            value.update({"status": status, "updated_at": self._now()})
            if result is not None:
                value["result"] = self._jsonSafe(result)
            if error:
                value["error"] = error
            self._writeUnlocked(run_id, value)

    def get(self, run_id: str) -> dict[str, Any] | None:
        path = self._path(run_id)
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None

    def listForOwner(self, owner_id: str) -> list[dict[str, Any]]:
        records = []
        if not self._root.is_dir():
            return records
        for path in sorted(self._root.glob("*.json")):
            value = self.get(path.stem)
            if value and value.get("owner_id") == owner_id:
                records.append(value)
        return records

    def _path(self, run_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", run_id):
            raise ValueError("Invalid workflow run id")
        return self._root / f"{run_id}.json"

    def _write(self, run_id: str, value: dict[str, Any]) -> None:
        with self._lock:
            self._writeUnlocked(run_id, value)

    def _writeUnlocked(self, run_id: str, value: dict[str, Any]) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        path = self._path(run_id)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _jsonSafe(value: Any) -> Any:
        try:
            json.dumps(value, ensure_ascii=False)
            return value
        except (TypeError, ValueError):
            return str(value)
