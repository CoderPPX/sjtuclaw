from datetime import datetime, timezone
import uuid
from pathlib import Path


class Workspace:
    """A sandboxed working directory bound to a session."""

    def __init__(
        self,
        root_path: Path,
        workspace_id: str | None = None,
        created_at: datetime | None = None,
    ) -> None:
        self._workspace_id: str = workspace_id or str(uuid.uuid4())
        self._root_path: Path = root_path.resolve()
        self._created_at: datetime = created_at or datetime.now(timezone.utc)

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    @property
    def root_path(self) -> Path:
        return self._root_path

    @property
    def created_at(self) -> datetime:
        return self._created_at
