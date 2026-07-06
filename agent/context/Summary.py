from datetime import datetime, timezone


class Summary:
    """Represents a compressed summary of old conversation turns.

    The Summary belongs to a Session and captures the long-term semantics
    of early conversation turns that have been compacted.
    """

    def __init__(self, content: str = "", updated_at: datetime | None = None) -> None:
        self._content = content
        self._updated_at = updated_at or datetime.now(timezone.utc)

    @property
    def content(self) -> str:
        return self._content

    @content.setter
    def content(self, value: str) -> None:
        self._content = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def updated_at(self) -> datetime:
        return self._updated_at

    @property
    def is_empty(self) -> bool:
        return not self._content.strip()
