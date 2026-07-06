from datetime import datetime, timezone
import uuid


class Memory:
    """Represents a single long-term fact stored across sessions."""

    def __init__(
        self,
        content: str,
        memory_id: str | None = None,
        created_at: datetime | None = None,
    ) -> None:
        self._memory_id = memory_id or str(uuid.uuid4())
        self._content = content
        self._created_at = created_at or datetime.now(timezone.utc)

    @property
    def memory_id(self) -> str:
        return self._memory_id

    @property
    def content(self) -> str:
        return self._content

    @property
    def created_at(self) -> datetime:
        return self._created_at
