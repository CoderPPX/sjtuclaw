"""Standalone WebServer - API-only host that reuses the Gateway's business
routes on a single port.

Architecture:
    client -> http://localhost:<port>  ──►  WebServer (this module)
                                               │
                                               └── Gateway routes (/chat,
                                                   /chat/stream, /sessions,
                                                   /attachments, /approvals,
                                                   /downloads, /health, ...)
                                                   (reused via createGatewayApp)

The WebServer does NOT reimplement any business logic - every request is
handled by the existing Gateway routers. The WebGUI/CLI live on the "ui"
branch; master is an API-only core.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from agent.approval.ApprovalManager import ApprovalManager
from agent.runtime.AgentRuntime import AgentRuntime
from agent.sessions.SessionManager import SessionManager
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.DownloadRegistry import DownloadRegistry
from gateway.GatewayServer import createGatewayApp


def createWebServerApp(
    session_manager: SessionManager,
    agent_runtime: AgentRuntime,
    dev: bool = False,
) -> FastAPI:
    """Build a FastAPI app that mounts the Gateway routes (API-only).

    Args:
        session_manager: Runtime SessionManager (shared with Gateway).
        agent_runtime: Runtime AgentRuntime (shared with Gateway).
        dev: Development mode (reserved for logging verbosity).
    """
    # Reuse the Gateway app - this brings in /chat, /chat/stream, /sessions,
    # /attachments, /approvals, /downloads, /health with their CORS and SSE
    # handling. We do NOT reimplement any of them. Pass context_builder +
    # runtime_config so the config router can reload after Settings edits.
    from app.runtime import (
        getApprovalManager,
        getAttachmentIndex,
        getAttachmentStore,
        getContextBuilder,
        getDownloadRegistry,
        getRuntimeConfig,
        getWorkspaceManager,
        reloadModels,
    )
    try:
        cb = getContextBuilder()
        rc = getRuntimeConfig()
        wm = getWorkspaceManager()
        attachment_store = getAttachmentStore()
        attachment_index = getAttachmentIndex()
        download_registry = getDownloadRegistry()
        approval_manager = getApprovalManager()
    except Exception:
        cb = rc = wm = None
        attachment_store = AttachmentStore()
        attachment_index = AttachmentIndex(attachment_store)
        download_registry = DownloadRegistry()
        approval_manager = ApprovalManager()
    app = createGatewayApp(
        session_manager, agent_runtime, attachment_store, attachment_index,
        context_builder=cb, runtime_config=rc, model_reloader=reloadModels,
        workspace_manager=wm,
        download_registry=download_registry, approval_manager=approval_manager,
    )
    app.title = "SJTUClaw WebServer"

    @app.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        return JSONResponse({"name": "SJTUClaw WebServer", "status": "ok",
                             "docs": "/docs", "health": "/health"})

    return app
