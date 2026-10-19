"""PydanticAI toolset for bounded product workflows."""

from __future__ import annotations

import asyncio
import json
import anyio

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
            work = asyncio.create_task(asyncio.to_thread(
                runner.run,
                workflow_id,
                input,
                owner_id=ctx.deps.owner_id,
                owner_type=ctx.deps.owner_type,
                abort_event=ctx.deps.abort_event,
            ))
            try:
                result = await asyncio.shield(work)
            except asyncio.CancelledError:
                ctx.deps.abort_event.set()
                with anyio.move_on_after(10, shield=True):
                    try:
                        await asyncio.shield(work)
                    except Exception:
                        pass
                raise
            return json.dumps(result, ensure_ascii=False)
        except Exception as error:
            raise ToolFailed(f"Workflow failed: {error}") from error

    return toolset
