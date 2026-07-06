from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool import Tool


class ToolRegistryError(Exception):
    """Raised when tool registry operations fail."""
    pass


class ToolRegistry:
    """Registry of available tools.

    Stores Tool instances and provides access to their definitions
    and execution. All operations are provider-agnostic.
    """

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """Register a tool."""
        name = tool.definition.name
        if name in self._tools:
            raise ToolRegistryError(f"Tool '{name}' is already registered")
        self._tools[name] = tool

    def unregister(self, name: str) -> None:
        """Unregister a tool by name."""
        if name not in self._tools:
            raise ToolRegistryError(f"Tool '{name}' is not registered")
        del self._tools[name]

    def get(self, name: str) -> Tool | None:
        """Get a tool by name."""
        return self._tools.get(name)

    def listAll(self) -> list[Tool]:
        """Return all registered tools."""
        return list(self._tools.values())

    def definitions(self) -> list[ToolDefinition]:
        """Return definitions of all registered tools."""
        return [t.definition for t in self._tools.values()]
