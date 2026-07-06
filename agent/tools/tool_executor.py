from agent.tools.tool_call import ToolCall
from agent.tools.tool_result import ToolResult
from agent.tools.tool_registry import ToolRegistry


class ToolExecutor:
    """Executes tool calls using the ToolRegistry.

    This is the only module that calls Tool.execute(). Neither the
    AgentRuntime nor the ToolRegistry call execute directly.
    """

    def __init__(self, tool_registry: ToolRegistry) -> None:
        self._tool_registry: ToolRegistry = tool_registry
        self._session_id: str = ""

    def setSessionId(self, session_id: str) -> None:
        """Set the current session ID for tool execution context."""
        self._session_id = session_id

    def execute(self, tool_call: ToolCall) -> ToolResult:
        """Execute a single tool call.

        Args:
            tool_call: The tool call to execute.

        Returns:
            A ToolResult. If the tool doesn't exist or crashes,
            the result is marked as an error.
        """
        tool = self._tool_registry.get(tool_call.tool_name)
        if tool is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=tool_call.tool_name,
                result=f"Tool '{tool_call.tool_name}' not found",
                is_error=True,
            )

        # Inject session_id into tool call for workspace context
        if self._session_id and not tool_call.session_id:
            tool_call.session_id = self._session_id

        try:
            return tool.execute(tool_call)
        except Exception as e:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=tool_call.tool_name,
                result=f"Tool execution failed: {e}",
                is_error=True,
            )
