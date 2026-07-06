"""Skill-related tools for the tool registry."""

from agent.tools.tool import Tool
from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool_call import ToolCall
from agent.tools.tool_result import ToolResult
from agent.skills.skill_registry import SkillRegistry


class SelectSkillTool(Tool):
    """Tool for the LLM to request loading a skill."""

    def __init__(self, skill_registry: SkillRegistry) -> None:
        self._registry: SkillRegistry = skill_registry

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="select_skill",
            description="Request to use a specific skill to help complete the task",
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Name of the skill to use"},
                    "reason": {"type": "string", "description": "Why this skill is needed"},
                },
                "required": ["skill_name", "reason"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        skill_name = tool_call.arguments.get("skill_name", "")
        reason = tool_call.arguments.get("reason", "")
        skill = self._registry.get(skill_name)
        if skill is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="select_skill",
                result=f"Skill not found: {skill_name}",
                is_error=True,
            )
        # This tool only signals intent; actual loading is done by AgentRuntime
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="select_skill",
            result=f"Skill '{skill_name}' selected: {reason}",
        )
