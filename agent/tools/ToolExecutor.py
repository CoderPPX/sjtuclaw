from typing import Any

from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.tools.ToolRegistry import ToolRegistry


# JSON-schema type -> Python isinstance check. bool is excluded from
# integer/number because in JSON true/false are not numbers.
_TYPE_CHECKERS: dict[str, Any] = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
}


def _validateArguments(args: dict[str, Any], schema: dict[str, Any]) -> str | None:
    """Validate tool arguments against a JSON-schema fragment.

    Returns an error message string if invalid, or None if valid. This is a
    minimal validator (required fields + basic types) so the runtime does not
    blindly trust model output (README §5.3.3 / §5.7.4).
    """
    if not isinstance(args, dict):
        return f"Arguments must be an object, got {type(args).__name__}"

    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    required = schema.get("required", []) if isinstance(schema, dict) else []

    for field in required:
        if field not in args:
            return f"Missing required parameter: {field}"

    for key, value in args.items():
        prop = properties.get(key)
        if prop is None:
            # Undeclared parameter: allow it (extra fields are tolerated).
            continue
        expected = prop.get("type")
        if expected is None:
            continue
        checker = _TYPE_CHECKERS.get(expected)
        if checker is None:
            continue
        if not checker(value):
            return (f"Parameter {key!r} must be of type {expected}, "
                    f"got {type(value).__name__}")

    return None


class ToolExecutor:
    """Executes tool calls using the ToolRegistry.

    This is the only module that calls Tool.execute(). Neither the
    AgentRuntime nor the ToolRegistry call execute directly. It also validates
    tool arguments against the tool's schema before execution so the runtime
    does not trust model output unchecked.
    """

    def __init__(self, tool_registry: ToolRegistry) -> None:
        self._tool_registry = tool_registry

    def execute(self, tool_call: ToolCall) -> ToolResult:
        """Execute a single tool call.

        Args:
            tool_call: The tool call to execute (session_id must be set by the
                caller - the agent loop sets it per-call, not on this singleton,
                so concurrent runs don't race on shared state).

        Returns:
            A ToolResult. If the tool doesn't exist, arguments are invalid, or
            the tool crashes, the result is marked as an error.
        """
        tool = self._tool_registry.get(tool_call.tool_name)
        if tool is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=tool_call.tool_name,
                result=f"Tool '{tool_call.tool_name}' not found",
                is_error=True,
            )

        # Validate arguments against the tool's schema (README §5.3.3/§5.7.4).
        err = _validateArguments(tool_call.arguments, tool.definition.parameters)
        if err is not None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=tool_call.tool_name,
                result=f"Invalid arguments: {err}",
                is_error=True,
            )

        try:
            return tool.execute(tool_call)
        except Exception as e:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=tool_call.tool_name,
                result=f"Tool execution failed: {e}",
                is_error=True,
            )
