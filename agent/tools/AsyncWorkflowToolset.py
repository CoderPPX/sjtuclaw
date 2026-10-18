"""PydanticAI toolset for bounded product workflows."""

from __future__ import annotations

import asyncio
import json

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.workflows.WorkflowRunner import WorkflowRunner


def buildAsyncWorkflowToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="workflows-async")

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session']})
    async def run_workflow(
        ctx: RunContext[PydanticRunDeps],
        workflow_id: str,
        input: dict,
    ) -> str:
        """Run a registered bounded read-only workflow."""
        registry = ctx.deps.workflow_registry
        if registry is None:
            raise ToolFailed("Workflows are not configured")
        try:
            runner = WorkflowRunner(
                registry,
                ctx.deps.workflow_run_store,
                read_only_only=True,
            )
            result = await asyncio.to_thread(
                runner.run,
                workflow_id,
                input,
                owner_id=ctx.deps.owner_id,
                owner_type=ctx.deps.owner_type,
            )
            return json.dumps(result, ensure_ascii=False)
        except Exception as error:
            raise ToolFailed(f"Workflow failed: {error}") from error

    return toolset
