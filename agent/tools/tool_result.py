class ToolResult:
    """Represents the result of executing a tool."""

    def __init__(
        self,
        tool_call_id: str = "",
        tool_name: str = "",
        result: str = "",
        is_error: bool = False,
    ) -> None:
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
