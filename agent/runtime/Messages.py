from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass
class ImageContent:
    """A single image carried in a UserMessage for multimodal requests.

    ``data`` is raw image bytes; it is NEVER persisted to session JSON (only
    ``attachment_ids`` is). ContextBuilder hydrates this transiently per request
    from the AttachmentStore; Adapters serialize it to provider-native blocks.
    """
    mime_type: str
    data: bytes


class BaseMessage:
    """Base class for all internal protocol messages."""

    _type: str = "base"

    def __init__(self, role: str, content: str, timestamp: datetime | None = None) -> None:
        self._role = role
        self._content = content
        self._timestamp = timestamp or datetime.now(timezone.utc)

    @property
    def role(self) -> str:
        return self._role

    @property
    def content(self) -> str:
        return self._content

    @property
    def timestamp(self) -> datetime:
        return self._timestamp

    def toDict(self) -> dict[str, Any]:
        return {
            "_type": self._type,
            "role": self._role,
            "content": self._content,
            "timestamp": self._timestamp.isoformat(),
        }

    @classmethod
    def fromDict(cls, data: dict) -> BaseMessage:
        _type = data.get("_type", "")
        ts = datetime.fromisoformat(data["timestamp"]) if "timestamp" in data else datetime.now(timezone.utc)
        if _type == "user":
            return UserMessage(
                content=data.get("content", ""),
                attachment_ids=data.get("attachment_ids") or [],
                timestamp=ts,
            )
        elif _type == "assistant":
            return AssistantMessage(content=data.get("content", ""), timestamp=ts)
        elif _type == "system":
            return SystemMessage(content=data.get("content", ""), timestamp=ts)
        elif _type == "tool_call":
            return ToolCallMessage(
                content=data.get("content", ""),
                tool_call_id=data.get("tool_call_id", ""),
                tool_name=data.get("tool_name", ""),
                arguments=data.get("arguments", {}),
                timestamp=ts,
            )
        elif _type == "tool_result":
            return ToolResultMessage(
                content=data.get("content", ""),
                tool_call_id=data.get("tool_call_id", ""),
                tool_name=data.get("tool_name", ""),
                result=data.get("result", ""),
                is_error=data.get("is_error", False),
                timestamp=ts,
            )
        else:
            return BaseMessage(role=data.get("role", "user"), content=data.get("content", ""), timestamp=ts)


class SystemMessage(BaseMessage):
    _type: str = "system"

    def __init__(self, content: str = "", timestamp: datetime | None = None) -> None:
        super().__init__("system", content, timestamp)


class UserMessage(BaseMessage):
    _type: str = "user"

    def __init__(
        self,
        content: str = "",
        attachment_ids: list[str] | None = None,
        images: list[ImageContent] | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        super().__init__("user", content, timestamp)
        # attachment_ids: persisted. Image attachments bound to this user turn.
        self._attachment_ids: list[str] = list(attachment_ids) if attachment_ids else []
        # images: transient, hydrated per-request by ContextBuilder. NEVER persisted.
        self._images: list[ImageContent] = list(images) if images else []

    @property
    def attachment_ids(self) -> list[str]:
        return self._attachment_ids

    @property
    def images(self) -> list[ImageContent]:
        return self._images

    def setImages(self, images: list[ImageContent]) -> None:
        """Set transient image payload (hydrated per-request; never persisted)."""
        self._images = list(images)

    def toDict(self) -> dict[str, Any]:
        d = super().toDict()
        d["attachment_ids"] = self._attachment_ids
        return d


class AssistantMessage(BaseMessage):
    _type: str = "assistant"

    def __init__(self, content: str = "", timestamp: datetime | None = None) -> None:
        super().__init__("assistant", content, timestamp)


class ToolCallMessage(BaseMessage):
    """Assistant message indicating a tool call request."""

    _type: str = "tool_call"

    def __init__(
        self,
        content: str = "",
        tool_call_id: str = "",
        tool_name: str = "",
        arguments: dict[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        super().__init__("assistant", content, timestamp)
        self._tool_call_id = tool_call_id
        self._tool_name = tool_name
        self._arguments = arguments or {}

    @property
    def tool_call_id(self) -> str:
        return self._tool_call_id

    @property
    def tool_name(self) -> str:
        return self._tool_name

    @property
    def arguments(self) -> dict[str, Any]:
        return self._arguments

    def toDict(self) -> dict[str, Any]:
        d = super().toDict()
        d.update({
            "tool_call_id": self._tool_call_id,
            "tool_name": self._tool_name,
            "arguments": self._arguments,
        })
        return d


class ToolResultMessage(BaseMessage):
    """Message containing the result of a tool execution."""

    _type: str = "tool_result"

    def __init__(
        self,
        content: str = "",
        tool_call_id: str = "",
        tool_name: str = "",
        result: str = "",
        is_error: bool = False,
        timestamp: datetime | None = None,
    ) -> None:
        super().__init__("tool", content, timestamp)
        self._tool_call_id = tool_call_id
        self._tool_name = tool_name
        self._result = result
        self._is_error = is_error

    @property
    def tool_call_id(self) -> str:
        return self._tool_call_id

    @property
    def tool_name(self) -> str:
        return self._tool_name

    @property
    def result(self) -> str:
        return self._result

    @property
    def is_error(self) -> bool:
        return self._is_error

    def toDict(self) -> dict[str, Any]:
        d = super().toDict()
        d.update({
            "tool_call_id": self._tool_call_id,
            "tool_name": self._tool_name,
            "result": self._result,
            "is_error": self._is_error,
        })
        return d
