from datetime import datetime, timezone
import uuid


class Memory:
    """Represents a single long-term fact stored across sessions."""

    def __init__(
        self,
        content: str,
        memory_id: str | None = None,
        created_at: datetime | None = None,
        name: str = "",
    ) -> None:
        self._memory_id = memory_id or str(uuid.uuid4())
        self._name = name
        self._content = content
        self._created_at = created_at or datetime.now(timezone.utc)

    @property
    def memory_id(self) -> str:
        return self._memory_id

    @property
    def name(self) -> str:
        """A short label for the memory; used by delete-by-name and list."""
        return self._name

    @property
    def content(self) -> str:
        return self._content

    @property
    def created_at(self) -> datetime:
        return self._created_at
