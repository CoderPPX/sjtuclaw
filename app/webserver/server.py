"""Standalone WebServer - serves the WebGUI and reuses the Gateway's business
routes on a single port.

Architecture:
    browser -> http://localhost:<port>  ──►  WebServer (this module)
                                            │
                                            ├── Gateway routes (/chat,
                                            │   /chat/stream, /sessions,
                                            │   /attachments, /approvals,
                                            │   /downloads, /health, ...)
                                            │   (reused via createGatewayApp)
                                            │
                                            └── static / SPA fallback
                                                (app/webgui/index.html)

The WebServer does NOT reimplement any business logic - every API request is
handled by the existing Gateway routers. It only adds static-asset hosting and
SPA history-route fallback so a browser can open the full WebGUI at the root.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agent.approval.ApprovalManager import ApprovalManager
from agent.runtime.AgentRuntime import AgentRuntime
from agent.sessions.SessionManager import SessionManager
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.DownloadRegistry import DownloadRegistry
from gateway.GatewayServer import createGatewayApp

# The WebGUI lives in app/webgui/ (single-file React SPA today).
WEBGUI_DIR: Path = Path(__file__).resolve().parent.parent / "webgui"
INDEX_HTML: Path = WEBGUI_DIR / "index.html"

# Path prefixes that belong to the API / Gateway, not the SPA.
_API_PREFIXES: tuple[str, ...] = (
    "/chat", "/sessions", "/attachments", "/approvals", "/downloads", "/commands",
    "/config", "/workspace", "/health", "/docs", "/openapi.json", "/static",
)


def _isApiPath(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _API_PREFIXES)


def createWebServerApp(
    session_manager: SessionManager,
    agent_runtime: AgentRuntime,
    dev: bool = False,
) -> FastAPI:
    """Build a FastAPI app that combines Gateway routes + WebGUI static serving.

    Args:
        session_manager: Runtime SessionManager (shared with Gateway).
        agent_runtime: Runtime AgentRuntime (shared with Gateway).
        dev: Development mode - disable static caching, verbose.
    """
    # Reuse the Gateway app - this brings in /chat, /chat/stream, /sessions,
    # /attachments, /approvals, /downloads, /health with their CORS and SSE
    # handling. We do NOT reimplement any of them. Pass context_builder +
    # runtime_config so the config router can reload after Settings edits.
    from app.runtime import (
        getApprovalManager,
        getAttachmentIndex,
        getAttachmentStore,
        getCommandRegistry,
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
        command_registry = getCommandRegistry()
    except Exception:
        cb = rc = wm = None
        attachment_store = AttachmentStore()
        attachment_index = AttachmentIndex(attachment_store)
        download_registry = DownloadRegistry()
        approval_manager = ApprovalManager()
        command_registry = None
    app = createGatewayApp(
        session_manager, agent_runtime, attachment_store, attachment_index,
        context_builder=cb, runtime_config=rc, model_reloader=reloadModels,
        workspace_manager=wm,
        download_registry=download_registry, approval_manager=approval_manager,
        command_registry=command_registry,
    )
    app.title = "SJTUClaw WebServer"

    # Optional static mount for JS/CSS assets.
    if WEBGUI_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEBGUI_DIR)), name="static")

    cache_headers = {"Cache-Control": "no-store"} if dev else {"Cache-Control": "public, max-age=300"}

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(str(INDEX_HTML), media_type="text/html", headers=cache_headers)

    @app.get("/ui", include_in_schema=False)
    async def ui() -> FileResponse:
        return FileResponse(str(INDEX_HTML), media_type="text/html", headers=cache_headers)

    # SPA history-route fallback: any GET that isn't an API/static path
    # returns index.html so client-side routing works on deep links /
    # refreshes. Non-GET 404s and unknown API paths return JSON 404.
    @app.exception_handler(404)
    async def spaFallback(request: Request, exc: HTTPException) -> Any:
        if request.method == "GET" and not _isApiPath(request.url.path):
            return FileResponse(str(INDEX_HTML), media_type="text/html", headers=cache_headers)
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    return app
