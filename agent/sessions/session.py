from datetime import datetime, timezone
import uuid

from agent.runtime.conversation import Conversation


class Session:
    """Represents a single conversation session.

    Each session has its own Conversation instance for message history,
    along with metadata like title and creation time.
    """

    def __init__(self, session_id: str | None = None, title: str = "Default") -> None:
        self._session_id = session_id or str(uuid.uuid4())
        self._title = title
        self._conversation = Conversation()
        self._created_at = datetime.now(timezone.utc)
        self._updated_at = datetime.now(timezone.utc)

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
    def conversation(self) -> Conversation:
        return self._conversation

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def updated_at(self) -> datetime:
        return self._updated_at

    def touch(self) -> None:
        """Update the updated_at timestamp."""
        self._updated_at = datetime.now(timezone.utc)
