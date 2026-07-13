from datetime import datetime, timezone
from typing import Any
import uuid


class ApprovalRequest:
    """Represents a pending approval request for a tool execution."""

    def __init__(
        self,
        session_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        approval_id: str | None = None,
        status: str = "pending",
        created_at: datetime | None = None,
        reason: str = "",
        resolved_by: str = "",
    ) -> None:
        self._approval_id: str = approval_id or str(uuid.uuid4())
        self._session_id: str = session_id
        self._tool_call_id: str = tool_call_id
        self._tool_name: str = tool_name
        self._arguments: dict[str, Any] = arguments
        self._status: str = status  # pending, approved, rejected, expired, executed
        self._created_at: datetime = created_at or datetime.now(timezone.utc)
        self._reason: str = reason
        # Who resolved this approval (Phase 2 transparency/audit):
        # "" / "user" (prompted decision), "auto:rule" / "auto:mode" (auto-approve),
        # "plan" / "deny" (auto-reject), "timeout" (expired).
        self._resolved_by: str = resolved_by

    @property
    def approval_id(self) -> str:
        return self._approval_id

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def tool_call_id(self) -> str:
        return self._tool_call_id

    @property
    def tool_name(self) -> str:
        return self._tool_name

    @property
    def arguments(self) -> dict:
        return self._arguments

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = value

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def reason(self) -> str:
        """User-supplied reason (e.g. rejection rationale). Empty by default."""
        return self._reason

    @reason.setter
    def reason(self, value: str) -> None:
        self._reason = value

    @property
    def resolved_by(self) -> str:
        """Who resolved this approval (user / auto:rule / auto:mode / plan / deny / timeout)."""
        return self._resolved_by

    @resolved_by.setter
    def resolved_by(self, value: str) -> None:
        self._resolved_by = value

    def toDict(self) -> dict[str, Any]:
        return {
            "approval_id": self._approval_id,
            "session_id": self._session_id,
            "tool_call_id": self._tool_call_id,
            "tool_name": self._tool_name,
            "arguments": self._arguments,
            "status": self._status,
            "created_at": self._created_at.isoformat(),
            "reason": self._reason,
            "resolved_by": self._resolved_by,
        }

    @classmethod
    def fromDict(cls, data: dict[str, Any]) -> "ApprovalRequest":
        return cls(
            approval_id=data["approval_id"],
            session_id=data["session_id"],
            tool_call_id=data["tool_call_id"],
            tool_name=data["tool_name"],
            arguments=data.get("arguments", {}),
            status=data.get("status", "pending"),
            created_at=datetime.fromisoformat(data["created_at"]) if "created_at" in data else None,
            reason=data.get("reason", ""),
            resolved_by=data.get("resolved_by", ""),
        )
