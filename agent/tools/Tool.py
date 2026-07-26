from abc import ABC, abstractmethod
from typing import Any

from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult


class Tool(ABC):
    """Abstract base class for all tools.

    Every tool provides a definition (metadata) and an execute method.
    Tools do NOT know about OpenAI, Anthropic, or any provider format.
    """

    @property
    @abstractmethod
    def definition(self) -> ToolDefinition:
        """Return the tool's definition."""
        ...

    @abstractmethod
    def execute(self, tool_call: ToolCall) -> ToolResult:
        """Execute the tool with the given arguments.

        Args:
            tool_call: The tool call to execute.

        Returns:
            A ToolResult with the execution result or error.
        """
        ...

    def approvalHint(self, arguments: dict[str, Any]) -> str:
        """Extra, user-facing context for the approval card (default: none).

        This is shown to the *user* (not the LLM) when a write tool needs
        approval, so a tool can surface code-resolved values the LLM never sees
        in its arguments -- e.g. a reply target computed from prior reads.
        Returns "" by default; tools override it as needed.
        """
        return ""
