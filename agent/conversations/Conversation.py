from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

try:
    from pydantic_ai import ModelMessage
except ImportError:  # pragma: no cover - dependency is installed by the new backend
    ModelMessage = Any  # type: ignore[misc,assignment]


ConversationType = Literal["session", "chat"]


class OwnerKey(BaseModel):
    """Type-qualified owner identity used by locks, storage and API bridges."""

    model_config = ConfigDict(frozen=True)

    owner_type: ConversationType
    owner_id: str = Field(min_length=1)

    @property
    def lockKey(self) -> str:
        return f"{self.owner_type}:{self.owner_id}"


class ConversationRecord(BaseModel):
    """One persisted Chat or Session without runtime-specific state."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    owner_type: ConversationType
    owner_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    workspace_path: str | None = None
    approval_mode: str = "ask"
    model_selection: dict[str, Any] | None = None
    history: list[ModelMessage] = Field(default_factory=list)
    summary: str = ""
    compacted_up_to: int = Field(default=0, ge=0)
    presented_attachment_ids: list[str] = Field(default_factory=list)
    skill_usage: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    version: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validateWorkspaceBoundary(self) -> "ConversationRecord":
        if self.owner_type == "session" and not self.workspace_path:
            raise ValueError("Session conversations require workspace_path")
        if self.owner_type == "chat" and self.workspace_path is not None:
            raise ValueError("Chat conversations cannot have workspace_path")
        return self

    @property
    def ownerKey(self) -> OwnerKey:
        return OwnerKey(owner_type=self.owner_type, owner_id=self.owner_id)

    def touched(self) -> "ConversationRecord":
        """Return a copy with a fresh update timestamp."""
        return self.model_copy(
            update={"updated_at": datetime.now(timezone.utc)},
            deep=True,
        )
