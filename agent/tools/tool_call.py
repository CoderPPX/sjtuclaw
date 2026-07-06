from typing import Any
import uuid


class ToolCall:
    """Represents a request to execute a specific tool."""

    def __init__(
        self,
        tool_call_id: str | None = None,
        tool_name: str = "",
        arguments: dict[str, Any] | None = None,
    ) -> None:
        self._tool_call_id = tool_call_id or str(uuid.uuid4())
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
