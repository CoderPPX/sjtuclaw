from fastapi import APIRouter, HTTPException

from agent.runtime.Messages import BaseMessage
from agent.sessions.SessionManager import SessionManager
from agent.sessions.SessionStore import SessionStoreError
from agent.workspace.WorkspaceManager import WorkspaceManager, WorkspaceManagerError
from gateway.GatewaySchemas import (
    SessionCreateRequest, SessionResponse, SessionUpdateRequest,
)


def serializeMessage(msg: BaseMessage) -> dict:
    """Serialize a Protocol Message to a typed dict for the UI.

    Derives from BaseMessage.toDict() (the persistence schema) so the field
    definitions live in one place. Only remaps the persistence '_type' key to
    the UI 'type' key; all other fields come from the shared schema unchanged.
    """
    d = msg.toDict()
    t = d["_type"]
    if t in ("user", "assistant"):
        return {"type": t, "role": d["role"], "content": d["content"]}
    if t == "tool_call":
        return {
            "type": "tool_call", "role": d["role"],
            "content": d["content"], "tool_name": d["tool_name"],
            "arguments": d["arguments"], "tool_call_id": d["tool_call_id"],
        }
    if t == "tool_result":
        return {
            "type": "tool_result", "role": d["role"],
            "content": d["result"], "tool_name": d["tool_name"],
            "result": d["result"], "is_error": d["is_error"],
            "tool_call_id": d["tool_call_id"],
        }
    return {"type": "system", "role": d["role"], "content": d["content"]}


def _toResponse(session, include_messages: bool = False) -> SessionResponse:
    return SessionResponse(
        session_id=session.session_id,
        title=session.title,
        workspace=session.workspace_path,
        approval_mode=session.approval_mode,
        created_at=session.created_at.isoformat(),
        updated_at=session.updated_at.isoformat(),
        message_count=len(session.conversation.getMessages()),
        compacted_up_to=session.compacted_up_to,
        messages=[serializeMessage(m) for m in session.conversation.getMessages()] if include_messages else [],
    )


def createSessionRouter(
    session_manager: SessionManager,
    workspace_manager: WorkspaceManager | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/sessions", tags=["sessions"])

    @router.get("", response_model=list[SessionResponse])
    async def listSessions() -> list[SessionResponse]:
        return [_toResponse(s) for s in session_manager.list()]

    @router.post("", response_model=SessionResponse)
    async def createSession(req: SessionCreateRequest) -> SessionResponse:
        # SessionManager.new() validates that the workspace path is an
        # existing directory — a session can never exist without one.
        try:
            session = session_manager.new(req.workspace, req.title)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except SessionStoreError as e:
            raise HTTPException(status_code=500, detail=f"Failed to persist session: {e}")
        # Bind the workspace in-memory so tools can resolve paths immediately.
        if workspace_manager is not None:
            try:
                workspace_manager.bindWorkspace(session.session_id, session.workspace_path)
            except WorkspaceManagerError as e:
                raise HTTPException(status_code=400, detail=str(e))
        return _toResponse(session)

    @router.get("/{session_id}", response_model=SessionResponse)
    async def getSession(session_id: str) -> SessionResponse:
        # loadOrGet: read-only, does not hijack the global current-session pointer.
        session = session_manager.loadOrGet(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return _toResponse(session, include_messages=True)

    @router.delete("/{session_id}")
    async def deleteSession(session_id: str) -> dict[str, bool]:
        if not session_manager.delete(session_id):
            raise HTTPException(status_code=404, detail="Session not found")
        session_manager.saveAll()
        return {"ok": True}

    @router.patch("/{session_id}", response_model=SessionResponse)
    async def updateSession(session_id: str, req: SessionUpdateRequest) -> SessionResponse:
        # SessionUpdateRequest forbids extra fields, so a "workspace" key in
        # the body is rejected here with 422 before reaching the rename logic.
        try:
            if not session_manager.rename(session_id, req.title):
                raise HTTPException(status_code=404, detail="Session not found")
        except SessionStoreError as e:
            raise HTTPException(status_code=500, detail=f"Failed to persist session: {e}")
        # Return the session we just renamed (loadOrGet is read-only, does not
        # depend on whichever session happens to be current).
        session = session_manager.loadOrGet(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return _toResponse(session)

    return router
