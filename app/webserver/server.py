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

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.webgui.UiConfig import UiConfigError, loadUiConfig
from agent.runtime.AgentRuntime import AgentRuntime
from agent.sessions.SessionManager import SessionManager

# The WebGUI lives in app/webgui/ (single-file React SPA today).
WEBGUI_DIR: Path = Path(__file__).resolve().parent.parent / "webgui"
INDEX_HTML: Path = WEBGUI_DIR / "index.html"

# Path prefixes that belong to the API / Gateway, not the SPA.
_API_PREFIXES: tuple[str, ...] = (
    "/chat", "/chats", "/sessions", "/attachments", "/approvals", "/downloads", "/commands",
    "/config", "/workspace", "/health", "/docs", "/openapi.json", "/static",
)


def _isApiPath(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _API_PREFIXES)


# index.html is read once and cached; the per-entry UI config is injected into
# the cached text on each serve (see _renderIndex).
_INDEX_RAW: str | None = None


def _indexHtml() -> str:
    global _INDEX_RAW
    if _INDEX_RAW is None:
        _INDEX_RAW = INDEX_HTML.read_text(encoding="utf-8")
    return _INDEX_RAW


def _entryFrom(request: Request) -> str:
    """Resolve the UI entry from the ?entry= query param (default webserver)."""
    e = request.query_params.get("entry")
    return e if e in ("webgui", "webserver") else "webserver"


def _renderIndex(entry: str) -> str:
    """Return index.html with the per-entry UI config injected as a global.

    The SPA reads ``window.__UI_CONFIG__`` synchronously at load (before app.js
    runs) so the desktop (entry=webgui) and browser (entry=webserver) can
    default to different themes with no flash. On config error, inject ``null``
    so the SPA falls back to its hardcoded defaults.
    """
    try:
        cfg = loadUiConfig(entry)
        cfg_json = json.dumps(asdict(cfg))
    except UiConfigError:
        cfg_json = "null"
    script = f"<script>window.__UI_CONFIG__={cfg_json};</script>"
    html = _indexHtml()
    if "</head>" in html:
        return html.replace("</head>", script + "</head>", 1)
    return script + html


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
    # Reuse the Gateway app - single source of wiring lives in app.runtime
    # (buildGatewayApp). We do NOT reimplement /chat, /sessions, /attachments,
    # /approvals, /downloads, /health, /commands; they come from the Gateway.
    from app.runtime import buildGatewayApp
    app = buildGatewayApp(session_manager, agent_runtime)
    app.title = "SJTUClaw WebServer"

    # Optional static mount for JS/CSS assets.
    if WEBGUI_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEBGUI_DIR)), name="static")

    cache_headers = {"Cache-Control": "no-store"} if dev else {"Cache-Control": "public, max-age=300"}

    @app.get("/", include_in_schema=False)
    async def index(request: Request) -> HTMLResponse:
        return HTMLResponse(_renderIndex(_entryFrom(request)), headers=cache_headers)

    @app.get("/ui", include_in_schema=False)
    async def ui(request: Request) -> HTMLResponse:
        return HTMLResponse(_renderIndex(_entryFrom(request)), headers=cache_headers)

    # SPA history-route fallback: any GET that isn't an API/static path
    # returns index.html so client-side routing works on deep links /
    # refreshes. Non-GET 404s and unknown API paths return JSON 404.
    @app.exception_handler(404)
    async def spaFallback(request: Request, exc: HTTPException) -> Any:
        if request.method == "GET" and not _isApiPath(request.url.path):
            return HTMLResponse(_renderIndex(_entryFrom(request)), headers=cache_headers)
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    return app
