from __future__ import annotations

import json
from typing import Any

from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import ToolDefinition, SAFETY_READ_ONLY
from agent.tools.ToolResult import ToolResult
from agent.workflows.Workflow import WorkflowAborted
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.WorkflowRunner import WorkflowRunner
from agent.workflows.RunStore import RunStore


class RunWorkflowTool(Tool):
    """Expose registered, capability-scoped workflows as one generic tool."""

    def __init__(self, registry: WorkflowRegistry, run_store: RunStore | None = None) -> None:
        self._registry = registry
        self._runner = WorkflowRunner(registry, run_store, read_only_only=True)

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="run_workflow",
            description=(
                "Run a registered bounded workflow. Use workflow_id from the "
                "available workflow list; workflow execution is policy-scoped."
            ),
            safety_level=SAFETY_READ_ONLY,
            capabilities={"workflow.execute"},
            contexts={"session", "chat"},
            parameters={
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "string"},
                    "input": {"type": "object"},
                },
                "required": ["workflow_id", "input"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        workflow_id = str(tool_call.arguments.get("workflow_id", "")).strip()
        input_data: Any = tool_call.arguments.get("input")
        try:
            spec = self._registry.validateForExecution(
                workflow_id, read_only_only=True
            )
        except Exception as exc:
            return ToolResult(tool_call_id=tool_call.toolCallId, tool_name=self.definition.name,
                              result=str(exc), is_error=True)
        if not isinstance(input_data, dict):
            return ToolResult(tool_call_id=tool_call.toolCallId, tool_name=self.definition.name,
                              result="input must be an object", is_error=True)
        try:
            result = self._runner.run(
                workflow_id, input_data,
                owner_id=tool_call.sessionId,
                owner_type="session",
            )
            return ToolResult(tool_call_id=tool_call.toolCallId, tool_name=self.definition.name,
                              result=json.dumps(result, ensure_ascii=False))
        except WorkflowAborted as exc:
            return ToolResult(tool_call_id=tool_call.toolCallId, tool_name=self.definition.name,
                              result=str(exc), is_error=True)
        except Exception as exc:
            return ToolResult(tool_call_id=tool_call.toolCallId, tool_name=self.definition.name,
                              result=f"Workflow failed: {exc}", is_error=True)
