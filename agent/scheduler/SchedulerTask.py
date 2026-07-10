from datetime import datetime, timezone
from typing import Any
import uuid


class SchedulerTask:
    """Platform-agnostic scheduled task definition."""

    def __init__(
        self,
        session_id: str,
        name: str,
        prompt: str,
        cron_expression: str,
        enabled: bool = True,
        task_id: str | None = None,
        status: str = "waiting",
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> None:
        self._task_id = task_id or str(uuid.uuid4())
        self._session_id = session_id
        self._name = name
        self._prompt = prompt
        self._cron_expression = cron_expression
        self._enabled = enabled
        # waiting | running | completed | failed | disabled (README §7.3)
        self._status = "disabled" if not enabled else status
        self._created_at = created_at or datetime.now(timezone.utc)
        self._updated_at = updated_at or datetime.now(timezone.utc)

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def name(self) -> str:
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def prompt(self) -> str:
        return self._prompt

    @prompt.setter
    def prompt(self, value: str) -> None:
        self._prompt = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def cron_expression(self) -> str:
        return self._cron_expression

    @cron_expression.setter
    def cron_expression(self, value: str) -> None:
        self._cron_expression = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value
        # Reflect enable/disable in status (README §7.3).
        self._status = "waiting" if value else "disabled"
        self._updated_at = datetime.now(timezone.utc)

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def updated_at(self) -> datetime:
        return self._updated_at

    def touch(self) -> None:
        self._updated_at = datetime.now(timezone.utc)

    def toDict(self) -> dict[str, Any]:
        return {
            "task_id": self._task_id,
            "session_id": self._session_id,
            "name": self._name,
            "prompt": self._prompt,
            "cron_expression": self._cron_expression,
            "enabled": self._enabled,
            "status": self._status,
            "created_at": self._created_at.isoformat(),
            "updated_at": self._updated_at.isoformat(),
        }

    @classmethod
    def fromDict(cls, data: dict[str, Any]) -> "SchedulerTask":
        created_at = datetime.fromisoformat(data["created_at"]) if "created_at" in data else None
        updated_at = datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else None
        return cls(
            task_id=data["task_id"],
            session_id=data["session_id"],
            name=data["name"],
            prompt=data["prompt"],
            cron_expression=data["cron_expression"],
            enabled=data.get("enabled", True),
            status=data.get("status", "waiting"),
            created_at=created_at,
            updated_at=updated_at,
        )
