"""SJTUClaw Gateway Server — FastAPI-based HTTP entry point.

All external access (CLI, GUI, Web) goes through this gateway.
The gateway only calls AgentRuntime.run() — it never touches LLM,
Memory, Tool, Compaction, or Context directly.
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from agent.sessions.SessionManager import SessionManager
from agent.runtime.AgentRuntime import AgentRuntime
from gateway.SessionRouter import createSessionRouter
from gateway.AttachmentRouter import createAttachmentRouter
from gateway.AttachmentStore import AttachmentStore, AttachmentIndex
from gateway.GatewaySchemas import ChatRequest, ChatResponse


def createGatewayApp(
    session_manager: SessionManager,
    agent_runtime: AgentRuntime,
    attachment_store: AttachmentStore | None = None,
    attachment_index: AttachmentIndex | None = None,
) -> FastAPI:
    app = FastAPI(title="SJTUClaw Gateway", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Health check
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # Chat API
    @app.post("/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        try:
            reply = agent_runtime.run(req.session_id, req.message)
            return ChatResponse(
                assistant_message=reply,
                session_id=req.session_id,
            )
        except Exception as e:
            return ChatResponse(
                session_id=req.session_id,
                error=str(e),
            )

    # Session routes
    app.include_router(createSessionRouter(session_manager))

    # Attachment routes
    if attachment_store and attachment_index:
        app.include_router(
            createAttachmentRouter(attachment_store, attachment_index)
        )

    return app
