"""SJTUClaw Gateway Server — FastAPI-based HTTP entry point.

Active browser and desktop access goes through this gateway.
The gateway only calls the PydanticAI ConversationRunner — it never touches
provider, tool, compaction, or context internals directly.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

import asyncio
from contextlib import asynccontextmanager
import json
import inspect
from typing import Any

from fastapi import FastAPI, HTTPException
from gateway.BrowserAccess import BrowserAccessMiddleware
from gateway.Errors import installErrorHandlers
from agent.UserMessages import errorDescriptor, messageDescriptor
from starlette.responses import StreamingResponse

from agent.runtime.StreamEvents import (
    ApprovalAutoApprovedEvent, ApprovalExpiredEvent, ApprovalRequiredEvent,
    AskUserRequiredEvent,
    AssistantDeltaEvent, AssistantDoneEvent, ImageEvent, StatusEvent,
    ToolCallEvent, ToolResultEvent, RunActivityEvent, RunRetryEvent,
)
from agent.conversations.ConversationService import ConversationService
from gateway.ApprovalRouter import createApprovalRouter, createPermissionsRouter
from gateway.AskRouter import createAskRouter
from gateway.AttachmentRouter import createAttachmentRouter
from gateway.ChatRouter import createChatRouter
from gateway.SkillRouter import createSkillRouter
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.CommandRouter import createCommandRouter
from gateway.DownloadRouter import createDownloadRouter
from gateway.GatewaySchemas import ChatAbortRequest, ChatRequest, ChatResponse
from gateway.SchedulerRouter import createSchedulerRouter
from gateway.SessionRouter import createSessionRouter
from gateway.WorkspaceRouter import createWorkspaceRouter
from gateway.WorkflowRouter import createWorkflowRouter
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.RunStore import RunStore


def _stopAbandonedRun(
    pydantic_runner: Any,
    task: "asyncio.Task",
    handle: Any = None,
) -> bool:
    """Cancel only the exact submission associated with a disconnected stream."""
    if task.done():
        return False
    if handle is not None:
        pydantic_runner.cancelHandle(handle)
    else:
        task.cancel()
    return True


def _serializeEvent(ev: Any) -> dict[str, Any]:
    """Serialize a RuntimeEvent to a JSON-safe dict for SSE."""
    if isinstance(ev, RunActivityEvent):
        return {"type": "run_activity", "run_id": ev.run_id, "phase": ev.phase,
                "started_at": ev.started_at, "status": ev.status, "duration_ms": ev.duration_ms}
    if isinstance(ev, RunRetryEvent):
        return {"type":"run_retry", "run_id":ev.run_id, "request_seq":ev.request_seq,
                "attempt":ev.attempt, "max_retries":ev.max_retries}
    if isinstance(ev, AssistantDeltaEvent):
        return {"type": "text", "text": ev.text}
    if isinstance(ev, AssistantDoneEvent):
        return {"type": "done", "full_text": ev.text, **({"ui_message":ev.ui_message} if ev.ui_message else {})}
    if isinstance(ev, ToolCallEvent):
        return {
            "type": "tool_call",
            "tool_call_id": ev.tool_call_id,
            "tool_name": ev.tool_name,
            "arguments": ev.arguments,
        }
    if isinstance(ev, ToolResultEvent):
        return {
            "type": "tool_result",
            "tool_call_id": ev.tool_call_id,
            "tool_name": ev.tool_name,
            "result": ev.result,
            "is_error": ev.is_error,
        }
    if isinstance(ev, StatusEvent):
        return {"type": "status", "status": ev.status}
    if isinstance(ev, ApprovalRequiredEvent):
        return {
            "type": "approval_required",
            "approval_id": ev.approval_id,
            "tool_name": ev.tool_name,
            "arguments": ev.arguments,
            "risk_hint": ev.risk_hint,
            **({"risk_hint_ui": messageDescriptor(ev.risk_hint)} if messageDescriptor(ev.risk_hint) else {}),
        }
    if isinstance(ev, ApprovalExpiredEvent):
        return {
            "type": "approval_expired",
            "approval_id": ev.approval_id,
            "tool_name": ev.tool_name,
            "timeout_seconds": ev.timeout_seconds,
        }
    if isinstance(ev, ApprovalAutoApprovedEvent):
        return {
            "type": "approval_auto_approved",
            "approval_id": ev.approval_id,
            "tool_name": ev.tool_name,
            "arguments": ev.arguments,
            "reason": ev.reason,
        }
    if isinstance(ev, ImageEvent):
        return {
            "type": "image",
            "attachment_id": ev.attachment_id,
            "filename": ev.filename,
            "mime_type": ev.mime_type,
        }
    if isinstance(ev, AskUserRequiredEvent):
        return {
            "type": "ask_user",
            "ask_id": ev.ask_id,
            "tool_call_id": ev.tool_call_id,
            "question": ev.question,
            "options": ev.options,
            "allow_chat": ev.allow_chat,
        }
    return {"type": "unknown"}


def createGatewayApp(
    session_manager: ConversationService,
    attachment_store: AttachmentStore | None = None,
    attachment_index: AttachmentIndex | None = None,
    context_builder: Any = None,
    runtime_config: Any = None,
    model_reloader: Any = None,
    shell_reloader: Any = None,
    sjtu_reloader: Any = None,
    shuiyuan_reloader: Any = None,
    sjtu_login_opener: Any = None,
    sjtu_login_closer: Any = None,
    workspace_manager: Any = None,
    download_registry: Any = None,
    permission_rules: Any = None,
    command_registry: Any = None,
    intent_executor: Any = None,
    scheduler_manager: Any = None,
    skill_registry: Any = None,
    chat_manager: ConversationService | None = None,
    workflow_registry: WorkflowRegistry | None = None,
    workflow_run_store: RunStore | None = None,
    model_catalog: Any = None,
    pydantic_runner: Any = None,
    interaction_broker: Any = None,
    conversation_repository: Any = None,
) -> FastAPI:
    if pydantic_runner is None or conversation_repository is None:
        raise ValueError("Gateway requires a conversation runner and repository")
    if session_manager.repository is not conversation_repository or (chat_manager is not None and chat_manager.repository is not conversation_repository):
        raise ValueError("Gateway conversation services must share one repository")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # APScheduler fires from worker threads, but PydanticAI runs must use
        # the same loop as FastAPI so RunRegistry locks and InteractionBroker
        # futures are never shared across event loops.
        binder = getattr(scheduler_manager, "bindEventLoop", None)
        if callable(binder):
            binder(asyncio.get_running_loop())
            scheduler_manager.start()
        try:
            yield
        finally:
            unbinder = getattr(scheduler_manager, "unbindEventLoop", None)
            if callable(unbinder):
                unbinder(asyncio.get_running_loop())
                scheduler_manager.stop()
            closer = getattr(pydantic_runner, "aclose", None)
            if inspect.iscoroutinefunction(closer):
                await closer()

    app = FastAPI(title="SJTUClaw Gateway", version="0.1.0", lifespan=lifespan)
    installErrorHandlers(app)

    app.add_middleware(BrowserAccessMiddleware)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/models/catalog", tags=["models"])
    async def modelCatalog() -> dict[str, Any]:
        """Return the public provider/model catalog without credentials."""
        if model_catalog is None:
            raise HTTPException(status_code=503, detail=LocalizedText('errors.unavailable', "Model catalog is not configured"))
        return model_catalog.catalogDict()

    @app.post("/chat/abort")
    async def abortChat(req: ChatAbortRequest) -> dict[str, Any]:
        """Cancel the active owner run through its PydanticAI token."""
        if pydantic_runner is None:
            raise HTTPException(status_code=503, detail=LocalizedText('errors.unavailable', "PydanticAI runner is not configured"))
        ok = await pydantic_runner.abortAndWait(req.context_type, req.ownerId, run_id=req.run_id)
        return {"ok": bool(ok)}

    # Complete HTTP response
    @app.post("/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        try:
            if pydantic_runner is None:
                raise RuntimeError(LocalizedText('errors.unavailable', "PydanticAI runner is not configured"))
            reply = await pydantic_runner.runStream(
                req.context_type,
                req.ownerId,
                req.message,
                skill_name=req.skill,
            )
            return ChatResponse(
                assistant_message=reply,
                session_id=req.ownerId if req.context_type == "session" else "",
                chat_id=req.ownerId if req.context_type == "chat" else "",
                context_type=req.context_type,
            )
        except Exception as e:
            descriptor = errorDescriptor(e, "errors.agentFailed")
            return ChatResponse(
                session_id=req.ownerId if req.context_type == "session" else "",
                chat_id=req.ownerId if req.context_type == "chat" else "",
                context_type=req.context_type,
                error=descriptor["message"],
                error_ui=descriptor,
            )

    # Streaming chat — SSE (Server-Sent Events) token-by-token
    @app.post("/chat/stream")
    async def chatStream(req: ChatRequest) -> StreamingResponse:
        if pydantic_runner is None:
            raise HTTPException(status_code=503, detail=LocalizedText('errors.unavailable', "PydanticAI runner is not configured"))

        async def generatePydantic():
                queue: asyncio.Queue = asyncio.Queue()
                handle = pydantic_runner.createRun(req.context_type, req.ownerId)
                task = asyncio.create_task(
                    pydantic_runner.runStream(
                        req.context_type,
                        req.ownerId,
                        req.message,
                        queue.put_nowait,
                        skill_name=req.skill,
                        run_handle=handle,
                    )
                )
                handle.task = task

                def finish(done_task: asyncio.Task) -> None:
                    if not done_task.cancelled():
                        error = done_task.exception()
                        if error is not None:
                            queue.put_nowait({"error": True, "persisted":bool(getattr(error, "history_persisted", False)),
                                              **errorDescriptor(error,"errors.agentFailed")})
                    queue.put_nowait(None)

                task.add_done_callback(finish)
                try:
                    while True:
                        event = await queue.get()
                        if event is None:
                            break
                        if isinstance(event, dict) and "error" in event:
                            payload = {"type": "error", "message":event["message"], "detail": event["detail"], "code":event["code"],
                                       "params":event["params"], "persisted":event["persisted"]}
                        else:
                            payload = _serializeEvent(event)
                        yield (
                            f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                        ).encode("utf-8")
                    # finish() already serialized the exception once. Re-raising
                    # it here would tear down an otherwise valid SSE response.
                    await asyncio.gather(task, return_exceptions=True)
                except asyncio.CancelledError:
                    _stopAbandonedRun(
                        pydantic_runner, task, handle
                    )
                    raise
                finally:
                    _stopAbandonedRun(
                        pydantic_runner, task, handle
                    )

        return StreamingResponse(
            generatePydantic(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # Session routes
    app.include_router(createSessionRouter(session_manager, pydantic_runner,
        workspace_manager=workspace_manager, model_catalog=model_catalog))
    if chat_manager is not None:
        app.include_router(createChatRouter(chat_manager, pydantic_runner, model_catalog=model_catalog))
    if workflow_registry is not None and workflow_run_store is not None:
        app.include_router(createWorkflowRouter(workflow_registry, workflow_run_store))

    # Workspace routes (path validation for the session-creation flow)
    app.include_router(createWorkspaceRouter())

    # Attachment routes
    if attachment_store and attachment_index:
        app.include_router(
            createAttachmentRouter(attachment_store, attachment_index, conversation_repository, runner=pydantic_runner)
        )

    # Download routes (serve files registered by the create_download tool)
    if download_registry is not None:
        app.include_router(createDownloadRouter(download_registry))

    if permission_rules is not None:
        app.include_router(createPermissionsRouter(permission_rules))
        app.include_router(createApprovalRouter(permission_rules, interaction_broker, conversation_repository))
    if interaction_broker is not None:
        app.include_router(createAskRouter(interaction_broker, conversation_repository))

    # Scheduler routes (create/list/cancel/trigger/runs) - README §7.5.
    if scheduler_manager is not None:
        app.include_router(createSchedulerRouter(scheduler_manager))

    # Command routes (slash-command search/complete/dispatch -> Runtime)
    if command_registry is not None:
        app.include_router(createCommandRouter(command_registry, intent_executor))

    # Skills routes (skill index for frontends)
    if skill_registry is not None:
        app.include_router(createSkillRouter(skill_registry))

    # Config routes (Settings UI: models/runtime/personalize)
    from gateway.ConfigRouter import ConfigRouter
    app.include_router(ConfigRouter(
        context_builder, runtime_config, model_reloader, shell_reloader,
        model_catalog=model_catalog,
    ).createRouter())

    # SJTU auth routes (Settings->认证: status / begin / jcourse key)
    from gateway.AuthRouter import AuthRouter
    app.include_router(AuthRouter(
        sjtu_reloader=sjtu_reloader,
        shuiyuan_reloader=shuiyuan_reloader,
        login_opener=sjtu_login_opener,
        login_closer=sjtu_login_closer,
    ).createRouter())

    return app
