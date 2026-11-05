"""Gateway scheduler router - exposes scheduled-task management over HTTP.

All task CRUD + trigger + run-history go through here (README §7.5: every
frontend manages tasks via server-side interfaces, never executes them locally).
The router only delegates to SchedulerManager - it contains no scheduling logic.

  POST   /tasks                       create a task (cron or run_at)
  GET    /tasks                       list tasks (optional ?session_id= filter)
  GET    /tasks/{task_id}             get one task
  DELETE /tasks/{task_id}             cancel + delete a task
  POST   /tasks/{task_id}/trigger     fire a task immediately
  GET    /tasks/{task_id}/runs        execution history (README §7.3)
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText, redactError

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel


class CreateTaskPayload(BaseModel):
    session_id: str | None = None
    chat_id: str | None = None
    name: str
    prompt: str
    # Recurring (Unix cron) - mutually exclusive with run_at.
    cron_expression: str | None = None
    # One-shot (ISO-8601 datetime, e.g. "2026-07-13T15:30:00+08:00").
    run_at: str | None = None


def _enrich(task, scheduler_manager) -> dict[str, Any]:
    """Task dict + the scheduler's next fire time (for the UI list)."""
    d = task.toDict()
    nr = scheduler_manager.nextRunTime(task.taskId)
    d["next_run_at"] = nr.isoformat() if nr else None
    return d


def createSchedulerRouter(scheduler_manager) -> APIRouter:
    router = APIRouter(prefix="/tasks", tags=["tasks"])

    @router.get("")
    async def listTasks(
        session_id: str | None = Query(None, description="Filter by session"),
        chat_id: str | None = Query(None, description="Filter by chat"),
    ) -> list[dict[str, Any]]:
        tasks = await asyncio.to_thread(scheduler_manager.listTasks)
        if session_id and chat_id:
            raise HTTPException(status_code=400, detail=LocalizedText('errors.ownerRequired', "Filter by either session_id or chat_id, not both"))
        if session_id:
            tasks = [t for t in tasks if t.ownerType == "session" and t.sessionId == session_id]
        if chat_id:
            tasks = [t for t in tasks if t.ownerType == "chat" and t.ownerId == chat_id]
        return [_enrich(t, scheduler_manager) for t in tasks]

    @router.post("")
    async def createTask(payload: CreateTaskPayload) -> dict[str, Any]:
        try:
            if bool(payload.session_id) == bool(payload.chat_id):
                raise ValueError(LocalizedText('errors.ownerRequired', "Provide exactly one of session_id or chat_id"))
            owner_type = "chat" if payload.chat_id else "session"
            owner_id = payload.chat_id or payload.session_id
            assert owner_id is not None
            task = await asyncio.to_thread(
                lambda: scheduler_manager.createTask(
                    session_id=owner_id,
                    name=payload.name,
                    prompt=payload.prompt,
                    cron_expression=payload.cron_expression,
                    run_at=payload.run_at,
                    owner_type=owner_type,
                )
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return _enrich(task, scheduler_manager)

    @router.get("/{task_id}")
    async def getTask(task_id: str) -> dict[str, Any]:
        task = await asyncio.to_thread(scheduler_manager.getTask, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.taskNotFound', "Task not found"))
        return _enrich(task, scheduler_manager)

    @router.delete("/{task_id}")
    async def deleteTask(task_id: str) -> dict[str, str]:
        if not await asyncio.to_thread(scheduler_manager.deleteTask, task_id):
            raise HTTPException(status_code=404, detail=LocalizedText('errors.taskNotFound', "Task not found"))
        return {"ok": "deleted"}

    @router.post("/{task_id}/trigger")
    async def triggerTask(task_id: str) -> dict[str, str]:
        if not await asyncio.to_thread(scheduler_manager.triggerTask, task_id):
            raise HTTPException(status_code=404, detail=LocalizedText('errors.taskNotFound', "Task not found"))
        return {"ok": "triggered"}

    @router.get("/{task_id}/runs")
    async def listRuns(task_id: str) -> list[dict[str, Any]]:
        if await asyncio.to_thread(scheduler_manager.getTask, task_id) is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.taskNotFound', "Task not found"))
        # Project old diagnostic records without rewriting the stored history.
        records: list[dict[str, Any]] = []
        for record in await asyncio.to_thread(scheduler_manager.listRuns, task_id):
            projected = dict(record)
            if record.get("error"):
                projected["error"] = redactError(record["error"])
                descriptor = record.get("error_ui")
                if isinstance(descriptor, dict):
                    projected["error_ui"] = {**descriptor, **{
                        key: redactError(descriptor[key]) for key in ("message", "detail")
                        if isinstance(descriptor.get(key), str)}}
            records.append(projected)
        return records

    return router
