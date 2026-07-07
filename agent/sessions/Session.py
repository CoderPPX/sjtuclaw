from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import TYPE_CHECKING

from agent.runtime.Conversation import Conversation

if TYPE_CHECKING:
    from agent.context.Summary import Summary


class Session:
    """Represents a single conversation session.

    Each session has its own Conversation instance for message history,
    along with metadata like title, creation time, and compaction state.
    """

    def __init__(
        self,
        session_id: str | None = None,
        title: str = "Default",
        workspace_path: str = "",
        compacted_up_to: int = 0,
    ) -> None:
        self._session_id = session_id or str(uuid.uuid4())
        self._title = title
        self._workspace_path = workspace_path
        self._conversation = Conversation()
        self._created_at = datetime.now(timezone.utc)
        self._updated_at = datetime.now(timezone.utc)
        self._summary: Summary | None = None
        self._compacted_up_to = compacted_up_to

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def workspace_path(self) -> str:
        """Immutable filesystem path bound at session creation.

        A session's workspace is fixed when the session is created and can
        never change afterwards — there is intentionally no setter.
        """
        return self._workspace_path

    @property
    def conversation(self) -> Conversation:
        return self._conversation

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def updated_at(self) -> datetime:
        return self._updated_at

    @property
    def summary(self) -> Summary | None:
        return self._summary

    @summary.setter
    def summary(self, value: Summary | None) -> None:
        self._summary = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def compacted_up_to(self) -> int:
        return self._compacted_up_to

    @compacted_up_to.setter
    def compacted_up_to(self, value: int) -> None:
        if value < 0:
            raise ValueError("compacted_up_to must be non-negative")
        self._compacted_up_to = value
        self._updated_at = datetime.now(timezone.utc)

    def touch(self) -> None:
        """Update the updated_at timestamp."""
        self._updated_at = datetime.now(timezone.utc)
