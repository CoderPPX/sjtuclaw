from datetime import datetime, timezone
from typing import Any
import uuid


class AskRequest:
    """A persisted question the agent asked the user, awaiting an answer."""

    def __init__(
        self,
        session_id: str,
        tool_call_id: str,
        question: str,
        options: list[str] | None = None,
        allow_chat: bool = True,
        ask_id: str | None = None,
        status: str = "pending",
        answer: str = "",
        created_at: datetime | None = None,
        answered_at: datetime | None = None,
    ) -> None:
        self._ask_id: str = ask_id or str(uuid.uuid4())
        self._session_id: str = session_id
        self._tool_call_id: str = tool_call_id
        self._question: str = question
        self._options: list[str] = list(options or [])
        self._allow_chat: bool = bool(allow_chat)
        self._status: str = status  # pending, answered, expired, aborted
        self._answer: str = answer
        self._created_at: datetime = created_at or datetime.now(timezone.utc)
        self._answered_at: datetime | None = answered_at

    @property
    def askId(self) -> str:
        return self._ask_id

    @property
    def sessionId(self) -> str:
        return self._session_id

    @property
    def toolCallId(self) -> str:
        return self._tool_call_id

    @property
    def question(self) -> str:
        return self._question

    @property
    def options(self) -> list[str]:
        return list(self._options)

    @property
    def allowChat(self) -> bool:
        return self._allow_chat

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = value

    @property
    def answer(self) -> str:
        return self._answer

    @answer.setter
    def answer(self, value: str) -> None:
        self._answer = value

    @property
    def createdAt(self) -> datetime:
        return self._created_at

    @property
    def answeredAt(self) -> datetime | None:
        return self._answered_at

    def toDict(self) -> dict[str, Any]:
        return {
            "ask_id": self._ask_id,
            "session_id": self._session_id,
            "tool_call_id": self._tool_call_id,
            "question": self._question,
            "options": self._options,
            "allow_chat": self._allow_chat,
            "status": self._status,
            "answer": self._answer,
            "created_at": self._created_at.isoformat(),
            "answered_at": self._answered_at.isoformat() if self._answered_at else None,
        }

    @classmethod
    def fromDict(cls, data: dict[str, Any]) -> "AskRequest":
        return cls(
            ask_id=data["ask_id"],
            session_id=data["session_id"],
            tool_call_id=data["tool_call_id"],
            question=data.get("question", ""),
            options=data.get("options") or [],
            allow_chat=data.get("allow_chat", True),
            status=data.get("status", "pending"),
            answer=data.get("answer", ""),
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else None,
            answered_at=datetime.fromisoformat(data["answered_at"]) if data.get("answered_at") else None,
        )
