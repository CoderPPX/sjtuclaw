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
        cron_expression: str | None = None,
        enabled: bool = True,
        task_id: str | None = None,
        status: str = "waiting",
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        run_at: str | None = None,
        owner_type: str = "session",
    ) -> None:
        self._task_id = task_id or str(uuid.uuid4())
        if owner_type not in ("session", "chat"):
            raise ValueError("owner_type must be 'session' or 'chat'")
        self._owner_type = owner_type
        self._session_id = session_id
        self._name = name
        self._prompt = prompt
        self._cron_expression = cron_expression
        # One-shot tasks carry an ISO-8601 datetime in run_at (README §7.2).
        # Either cron_expression (recurring) or run_at (one-shot) must be set.
        self._run_at = run_at
        self._enabled = enabled
        # waiting | queued | running | completed | failed | disabled
        # (README §7.3). queued means the task fired but another turn for the
        # same Session/Chat currently holds the conversation lock.
        # A newly-created disabled task (default status "waiting") shows as
        # "disabled"; but a reloaded task keeps its terminal status (e.g. a
        # one-shot that completed then auto-disabled must stay "completed").
        self._status = "disabled" if (not enabled and status == "waiting") else status
        self._created_at = created_at or datetime.now(timezone.utc)
        self._updated_at = updated_at or datetime.now(timezone.utc)

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def owner_type(self) -> str:
        return self._owner_type

    @property
    def owner_id(self) -> str:
        return self._session_id

    @property
    def chat_id(self) -> str | None:
        return self._session_id if self._owner_type == "chat" else None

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
    def cron_expression(self) -> str | None:
        return self._cron_expression

    @cron_expression.setter
    def cron_expression(self, value: str | None) -> None:
        self._cron_expression = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def run_at(self) -> str | None:
        """ISO-8601 datetime for a one-shot task (README §7.2). None = recurring."""
        return self._run_at

    @run_at.setter
    def run_at(self, value: str | None) -> None:
        self._run_at = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def is_one_shot(self) -> bool:
        """True if this is a one-shot task (run_at set), False if recurring (cron)."""
        return self._run_at is not None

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
            "owner_type": self._owner_type,
            "owner_id": self.owner_id,
            "chat_id": self.chat_id,
            "name": self._name,
            "prompt": self._prompt,
            "cron_expression": self._cron_expression,
            "run_at": self._run_at,
            "one_shot": self.is_one_shot,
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
            session_id=data.get("session_id") or data.get("owner_id") or data.get("chat_id"),
            owner_type=data.get("owner_type", "session"),
            name=data["name"],
            prompt=data["prompt"],
            cron_expression=data.get("cron_expression"),
            run_at=data.get("run_at"),
            enabled=data.get("enabled", True),
            status=data.get("status", "waiting"),
            created_at=created_at,
            updated_at=updated_at,
        )
