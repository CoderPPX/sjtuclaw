from fastapi import APIRouter, HTTPException

from agent.runtime.Messages import (
    AssistantMessage, BaseMessage, ToolCallMessage, ToolResultMessage, UserMessage,
)
from agent.sessions.SessionManager import SessionManager
from gateway.GatewaySchemas import (
    SessionCreateRequest, SessionResponse, SessionUpdateRequest,
)


def serializeMessage(msg: BaseMessage) -> dict:
    """Serialize a Protocol Message to a typed dict for the UI."""
    if isinstance(msg, UserMessage):
        return {"type": "user", "role": "user", "content": msg.content}
    if isinstance(msg, AssistantMessage):
        return {"type": "assistant", "role": "assistant", "content": msg.content}
    if isinstance(msg, ToolCallMessage):
        return {
            "type": "tool_call", "role": "assistant",
            "content": msg.content, "tool_name": msg.tool_name,
            "arguments": msg.arguments,
        }
    if isinstance(msg, ToolResultMessage):
        return {
            "type": "tool_result", "role": "tool",
            "content": msg.result, "tool_name": msg.tool_name,
            "result": msg.result, "is_error": msg.is_error,
        }
    return {"type": "system", "role": msg.role, "content": msg.content}


def createSessionRouter(session_manager: SessionManager) -> APIRouter:
    router = APIRouter(prefix="/sessions", tags=["sessions"])

    @router.get("", response_model=list[SessionResponse])
    async def listSessions() -> list[SessionResponse]:
        return [
            SessionResponse(
                session_id=s.session_id,
                title=s.title,
                created_at=s.created_at.isoformat(),
                updated_at=s.updated_at.isoformat(),
                message_count=len(s.conversation.getMessages()),
                compacted_up_to=s.compacted_up_to,
            )
            for s in session_manager.list()
        ]

    @router.post("", response_model=SessionResponse)
    async def createSession(req: SessionCreateRequest) -> SessionResponse:
        session = session_manager.new()
        session.title = req.title
        return SessionResponse(
            session_id=session.session_id,
            title=session.title,
            created_at=session.created_at.isoformat(),
            updated_at=session.updated_at.isoformat(),
            message_count=0,
        )

    @router.get("/{session_id}", response_model=SessionResponse)
    async def getSession(session_id: str) -> SessionResponse:
        session = session_manager.switch(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return SessionResponse(
            session_id=session.session_id,
            title=session.title,
            created_at=session.created_at.isoformat(),
            updated_at=session.updated_at.isoformat(),
            message_count=len(session.conversation.getMessages()),
            compacted_up_to=session.compacted_up_to,
            messages=[serializeMessage(m) for m in session.conversation.getMessages()],
        )

    @router.delete("/{session_id}")
    async def deleteSession(session_id: str) -> dict[str, bool]:
        if not session_manager.delete(session_id):
            raise HTTPException(status_code=404, detail="Session not found")
        session_manager.saveAll()
        return {"ok": True}

    @router.patch("/{session_id}", response_model=SessionResponse)
    async def updateSession(session_id: str, req: SessionUpdateRequest) -> SessionResponse:
        if not session_manager.rename(session_id, req.title):
            raise HTTPException(status_code=404, detail="Session not found")
        session = session_manager.current()
        return SessionResponse(
            session_id=session_id,
            title=req.title,
            created_at=session.created_at.isoformat() if session else "",
            updated_at=session.updated_at.isoformat() if session else "",
            message_count=len(session.conversation.getMessages()) if session else 0,
        )

    return router
