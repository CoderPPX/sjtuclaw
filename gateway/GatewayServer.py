"""SJTUClaw Gateway Server — FastAPI-based HTTP entry point.

All external access (CLI, GUI, Web) goes through this gateway.
The gateway only calls the PydanticAI ConversationRunner — it never touches
provider, tool, compaction, or context internals directly.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import StreamingResponse

from agent.runtime.StreamEvents import (
    ApprovalAutoApprovedEvent, ApprovalRequiredEvent, AskUserRequiredEvent,
    AssistantDeltaEvent, AssistantDoneEvent, ImageEvent, StatusEvent,
    ToolCallEvent, ToolResultEvent,
)
from agent.sessions.SessionManager import SessionManager
from agent.chats.ChatManager import ChatManager
from gateway.ApprovalRouter import createApprovalRouter, createPermissionsRouter
from gateway.AskRouter import createAskRouter
from gateway.AttachmentRouter import createAttachmentRouter
from gateway.ChatRouter import createChatRouter
from gateway.PreviewRouter import createPreviewRouter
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


def _serializeEvent(ev: Any) -> dict[str, Any]:
    """Serialize a RuntimeEvent to a JSON-safe dict for SSE."""
    if isinstance(ev, AssistantDeltaEvent):
        return {"type": "text", "text": ev.text}
    if isinstance(ev, AssistantDoneEvent):
        return {"type": "done", "full_text": ev.text}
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
    session_manager: SessionManager,
    agent_runtime: Any,
    attachment_store: AttachmentStore | None = None,
    attachment_index: AttachmentIndex | None = None,
    context_builder: Any = None,
    runtime_config: Any = None,
    model_reloader: Any = None,
    shell_reloader: Any = None,
    workspace_manager: Any = None,
    download_registry: Any = None,
    approval_manager: Any = None,
    ask_manager: Any = None,
    command_registry: Any = None,
    intent_executor: Any = None,
    scheduler_manager: Any = None,
    preview_service: Any = None,
    skill_registry: Any = None,
    chat_manager: ChatManager | None = None,
    workflow_registry: WorkflowRegistry | None = None,
    workflow_run_store: RunStore | None = None,
    model_catalog: Any = None,
    pydantic_runner: Any = None,
    interaction_broker: Any = None,
    conversation_repository: Any = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # APScheduler fires from worker threads, but PydanticAI runs must use
        # the same loop as FastAPI so RunRegistry locks and InteractionBroker
        # futures are never shared across event loops.
        binder = getattr(scheduler_manager, "bindEventLoop", None)
        if callable(binder):
            binder(asyncio.get_running_loop())
        try:
            yield
        finally:
            unbinder = getattr(scheduler_manager, "unbindEventLoop", None)
            if callable(unbinder):
                unbinder(asyncio.get_running_loop())

    app = FastAPI(title="SJTUClaw Gateway", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/models/catalog", tags=["models"])
    async def modelCatalog() -> dict[str, Any]:
        """Return the public provider/model catalog without credentials."""
        if model_catalog is None:
            raise HTTPException(status_code=503, detail="Model catalog is not configured")
        return model_catalog.catalogDict()

    @app.post("/chat/abort")
    async def abortChat(req: ChatAbortRequest) -> dict[str, Any]:
        """Cancel the active owner run through its PydanticAI token."""
        if pydantic_runner is None:
            raise HTTPException(status_code=503, detail="PydanticAI runner is not configured")
        abort_and_wait = getattr(pydantic_runner, "abortAndWait", None)
        if callable(abort_and_wait):
            ok = await abort_and_wait(req.context_type, req.ownerId)
        else:
            ok = pydantic_runner.abort(req.context_type, req.ownerId)
        return {"ok": bool(ok)}

    # Non-streaming chat (backward compatible)
    @app.post("/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        try:
            if pydantic_runner is None:
                raise RuntimeError("PydanticAI runner is not configured")
            reply = await pydantic_runner.runStream(
                req.context_type,
                req.ownerId,
                req.message,
                skill_name=req.skill,
                allowed_tool_names=(
                    None
                    if req.context_type == "session"
                    else frozenset({
                        "read_attachment",
                        "ask_user",
                        "search_shuiyuan",
                        "check_shuiyuan_replies",
                        "read_shuiyuan_topic",
                        "get_shuiyuan_user",
                        "like_shuiyuan_post",
                        "react_shuiyuan_post",
                        "create_shuiyuan_topic",
                        "reply_shuiyuan",
                        "read_shuiyuan_posts",
                        "canvas_list_courses",
                        "canvas_list_assignments",
                        "canvas_get_assignment_detail",
                        "canvas_extract_assignment_links",
                        "canvas_list_announcements",
                        "canvas_list_quizzes",
                        "canvas_get_todo",
                        "canvas_list_files",
                        "canvas_get_course_updates",
                    })
                ),
            )
            return ChatResponse(
                assistant_message=reply,
                session_id=req.ownerId if req.context_type == "session" else "",
                chat_id=req.ownerId if req.context_type == "chat" else "",
                context_type=req.context_type,
            )
        except Exception as e:
            return ChatResponse(
                session_id=req.ownerId if req.context_type == "session" else "",
                chat_id=req.ownerId if req.context_type == "chat" else "",
                context_type=req.context_type,
                error=str(e),
            )

    # Streaming chat — SSE (Server-Sent Events) token-by-token
    @app.post("/chat/stream")
    async def chatStream(req: ChatRequest) -> StreamingResponse:
        if pydantic_runner is None:
            raise HTTPException(status_code=503, detail="PydanticAI runner is not configured")

        async def generatePydantic():
                queue: asyncio.Queue = asyncio.Queue()
                task = asyncio.create_task(
                    pydantic_runner.runStream(
                        req.context_type,
                        req.ownerId,
                        req.message,
                        queue.put_nowait,
                        skill_name=req.skill,
                        allowed_tool_names=(
                            None
                            if req.context_type == "session"
                            else frozenset({
                                "read_attachment",
                                "ask_user",
                                "search_shuiyuan",
                                "check_shuiyuan_replies",
                                "read_shuiyuan_topic",
                                "get_shuiyuan_user",
                                "like_shuiyuan_post",
                                "react_shuiyuan_post",
                                "create_shuiyuan_topic",
                                "reply_shuiyuan",
                                "read_shuiyuan_posts",
                                "canvas_list_courses",
                                "canvas_list_assignments",
                                "canvas_get_assignment_detail",
                                "canvas_extract_assignment_links",
                                "canvas_list_announcements",
                                "canvas_list_quizzes",
                                "canvas_get_todo",
                                "canvas_list_files",
                                "canvas_get_course_updates",
                            })
                        ),
                    )
                )

                def finish(done_task: asyncio.Task) -> None:
                    if not done_task.cancelled():
                        error = done_task.exception()
                        if error is not None:
                            queue.put_nowait({"error": str(error)})
                    queue.put_nowait(None)

                task.add_done_callback(finish)
                try:
                    while True:
                        event = await queue.get()
                        if event is None:
                            break
                        if isinstance(event, dict) and "error" in event:
                            payload = {"type": "error", "detail": event["error"]}
                        else:
                            payload = _serializeEvent(event)
                        yield (
                            f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                        ).encode("utf-8")
                    await task
                except asyncio.CancelledError:
                    if not task.done():
                        pydantic_runner.abort(req.context_type, req.ownerId)
                    raise
                finally:
                    if not task.done():
                        pydantic_runner.abort(req.context_type, req.ownerId)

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
    app.include_router(createSessionRouter(
        session_manager,
        workspace_manager,
        model_catalog,
        agent_runtime,
        repository=conversation_repository,
        pydantic_runner=pydantic_runner,
    ))
    if chat_manager is not None:
        app.include_router(createChatRouter(
            chat_manager,
            model_catalog,
            agent_runtime,
            repository=conversation_repository,
            pydantic_runner=pydantic_runner,
        ))
    if workflow_registry is not None and workflow_run_store is not None:
        app.include_router(createWorkflowRouter(workflow_registry, workflow_run_store))

    # Workspace routes (path validation for the session-creation flow)
    app.include_router(createWorkspaceRouter())

    # Attachment routes
    if attachment_store and attachment_index:
        app.include_router(
            createAttachmentRouter(attachment_store, attachment_index)
        )

    # Attachment preview routes (paged parsed preview: manifest/pages/tables)
    if preview_service is not None:
        app.include_router(createPreviewRouter(preview_service))

    # Download routes (serve files registered by the create_download tool)
    if download_registry is not None:
        app.include_router(createDownloadRouter(download_registry))

    # Approval routes (list / approve / reject-with-reason / add rule)
    # + permissions routes (read/switch mode, inspect rules) - Phase 2.
    if approval_manager is not None:
        app.include_router(createApprovalRouter(approval_manager, interaction_broker))
        app.include_router(createPermissionsRouter(approval_manager))

    # Ask routes (agent->user questions; the user answers via /asks/{id}/answer).
    if ask_manager is not None:
        app.include_router(createAskRouter(ask_manager, interaction_broker))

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

    return app
