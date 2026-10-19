from __future__ import annotations

from agent.UserMessages import LocalizedText

import asyncio
import json
import threading
import anyio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from agent.workflows.RunStore import RunStore
from agent.workflows.Workflow import WorkflowPolicyError
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.WorkflowRunner import WorkflowRunner


class WorkflowRunRequest(BaseModel):
    workflow_id: str
    input: dict[str, Any] = Field(default_factory=dict)
    owner_id: str = ""
    owner_type: str = "session"


def createWorkflowRouter(registry: WorkflowRegistry, run_store: RunStore) -> APIRouter:
    router = APIRouter(prefix="/workflows", tags=["workflows"])
    runner = WorkflowRunner(registry, run_store, read_only_only=True)

    async def waitWork(work: asyncio.Task, abort: threading.Event) -> Any:
        try:
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            abort.set()
            with anyio.move_on_after(10, shield=True):
                try:
                    await asyncio.shield(work)
                except Exception:
                    pass
            raise

    @router.get("")
    async def listWorkflows() -> list[dict[str, Any]]:
        return [
            {
                "workflow_id": spec.workflow_id,
                "description": spec.description,
                "capabilities": sorted(spec.capabilities),
                "max_tool_calls": spec.max_tool_calls,
                "max_concurrency": spec.max_concurrency,
            }
            for spec in registry.listAll()
        ]

    @router.post("/run")
    async def runWorkflow(req: WorkflowRunRequest) -> dict[str, Any]:
        try:
            registry.validateForExecution(req.workflow_id, read_only_only=True)
        except WorkflowPolicyError as exc:
            status = 404 if registry.get(req.workflow_id) is None else 403
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        events: list[dict[str, Any]] = []
        abort = threading.Event()
        try:
            work = asyncio.create_task(asyncio.to_thread(
                runner.run,
                req.workflow_id,
                req.input,
                owner_id=req.owner_id,
                owner_type=req.owner_type,
                event_sink=events.append,
                abort_event=abort,
            ))
            result = await waitWork(work, abort)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        run_id = events[0].get("run_id") if events else ""
        return {"run_id": run_id, "result": result, "events": events}

    @router.post("/run/stream")
    async def streamWorkflow(req: WorkflowRunRequest) -> StreamingResponse:
        try:
            registry.validateForExecution(req.workflow_id, read_only_only=True)
        except WorkflowPolicyError as exc:
            status = 404 if registry.get(req.workflow_id) is None else 403
            raise HTTPException(status_code=status, detail=str(exc)) from exc

        async def generate():
            queue: asyncio.Queue = asyncio.Queue()
            loop = asyncio.get_running_loop()
            abort = threading.Event()

            def on_event(event: dict[str, Any]) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, event)

            def run_in_thread() -> None:
                try:
                    runner.run(
                        req.workflow_id, req.input,
                        owner_id=req.owner_id, owner_type=req.owner_type,
                        event_sink=on_event,
                        abort_event=abort,
                    )
                except Exception as exc:
                    loop.call_soon_threadsafe(queue.put_nowait, {
                        "type": "run.failed", "error": str(exc),
                    })
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, None)

            work = asyncio.create_task(asyncio.to_thread(run_in_thread))
            try:
                while True:
                    event = await queue.get()
                    if event is None:
                        break
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
            finally:
                abort.set()
                with anyio.move_on_after(10, shield=True):
                    await waitWork(work, abort)

        return StreamingResponse(
            generate(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    @router.get("/runs/{run_id}")
    async def getWorkflowRun(run_id: str) -> dict[str, Any]:
        value = run_store.get(run_id)
        if value is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.taskNotFound', "Workflow run not found"))
        return value

    return router
