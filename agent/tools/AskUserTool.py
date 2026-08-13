from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, ToolDefinition
from agent.tools.ToolResult import ToolResult


class AskUserTool(Tool):
    """Ask the user a question and wait for their answer before continuing.

    The actual suspension is owned by the runtime (``AgentRuntime._executeAskUser``),
    which mirrors the approval wait: it emits an ``ask_user`` SSE event and blocks
    in ``AskManager.waitForAnswer`` until the user answers via ``/asks/{id}/answer``.
    ``execute()`` is a defensive fallback and should never be reached in a run.
    """

    def __init__(self, manager) -> None:
        self._manager = manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="ask_user",
            description=(
                "Ask the user a question and wait for their answer before continuing. "
                "Use only when you genuinely need information or a decision the user "
                "has not already provided. Keep the question short and, when a fixed "
                "choice exists, list 2-5 options; leave allow_chat true so the user "
                "can reply in their own words instead of picking an option."
            ),
            safety_level=SAFETY_READ_ONLY,
            capabilities={"ask_user"},
            contexts={"session", "chat"},
            parameters={
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The question for the user, in the user's language.",
                    },
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional multiple-choice options (2-5).",
                    },
                    "allow_chat": {
                        "type": "boolean",
                        "description": "Whether the user may reply with free text instead of picking an option. Default true.",
                    },
                },
                "required": ["question"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name=tool_call.toolName,
            result="ask_user is handled by the runtime; it cannot execute directly.",
            is_error=True,
        )
