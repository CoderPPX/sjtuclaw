from fastapi import APIRouter, HTTPException
from pathlib import Path
import uuid

from agent.runtime.Messages import BaseMessage
from agent.sessions.SessionManager import SessionManager
from agent.sessions.SessionStore import SessionStoreError
from agent.workspace.WorkspaceManager import WorkspaceManager, WorkspaceManagerError
from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.HistoryCodec import historyToLegacyMessages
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


def _modelMetadata(session, model_catalog: ModelCatalog | None) -> tuple[object, bool]:
    selection = session.modelSelection
    if model_catalog is None:
        return selection, True
    effective = selection or model_catalog.defaultSelection
    try:
        effective = model_catalog.resolve(effective).selection
        return effective, True
    except ModelCatalogError:
        return effective, False


def _toResponse(
    session, include_messages: bool = False,
    model_catalog: ModelCatalog | None = None,
) -> SessionResponse:
    selection, available = _modelMetadata(session, model_catalog)
    return SessionResponse(
        session_id=session.sessionId,
        title=session.title,
        workspace=session.workspacePath,
        approval_mode=session.approvalMode,
        model_selection=selection,
        model_available=available,
        created_at=session.createdAt.isoformat(),
        updated_at=session.updatedAt.isoformat(),
        message_count=len(session.conversation.getMessages()),
        compacted_up_to=session.compactedUpTo,
        messages=[serializeMessage(m) for m in session.conversation.getMessages()] if include_messages else [],
    )


def _recordResponse(record, include_messages: bool, model_catalog):
    selection = record.model_selection
    available = True
    if model_catalog is not None:
        effective = selection or model_catalog.defaultSelection
        try:
            selection = model_catalog.resolve(effective).selection
        except ModelCatalogError:
            available = False
    return SessionResponse(
        session_id=record.owner_id,
        title=record.title,
        workspace=record.workspace_path or "",
        approval_mode=record.approval_mode,
        model_selection=selection,
        model_available=available,
        created_at=record.created_at.isoformat(),
        updated_at=record.updated_at.isoformat(),
        message_count=len(record.history),
        compacted_up_to=record.compacted_up_to,
        messages=[
            serializeMessage(message)
            for message in historyToLegacyMessages(record.history)
        ] if include_messages else [],
    )


def createSessionRouter(
    session_manager: SessionManager,
    workspace_manager: WorkspaceManager | None = None,
    model_catalog: ModelCatalog | None = None,
    agent_runtime=None,
    repository=None,
    pydantic_runner=None,
) -> APIRouter:
    router = APIRouter(prefix="/sessions", tags=["sessions"])

    @router.get("", response_model=list[SessionResponse])
    async def listSessions() -> list[SessionResponse]:
        if repository is not None:
            records = await repository.list("session")
            return [_recordResponse(record, False, model_catalog) for record in records]
        return [_toResponse(s, model_catalog=model_catalog) for s in session_manager.list()]

    @router.post("", response_model=SessionResponse)
    async def createSession(req: SessionCreateRequest) -> SessionResponse:
        if repository is not None:
            root = Path(req.workspace).expanduser().resolve()
            if not root.is_dir():
                raise HTTPException(status_code=400, detail="Workspace does not exist or is not a directory")
            selection = (
                model_catalog.validateSelection(req.model_selection)
                if model_catalog is not None and req.model_selection is not None
                else req.model_selection
            )
            record = ConversationRecord(
                owner_type="session",
                owner_id=str(uuid.uuid4()),
                title=req.title.strip() or "New Session",
                workspace_path=str(root),
                model_selection=(
                    selection.model_dump(mode="json")
                    if selection is not None else None
                ),
            )
            try:
                await repository.create(record)
            except ModelCatalogError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            if workspace_manager is not None:
                try:
                    workspace_manager.bindWorkspace(record.owner_id, record.workspace_path)
                except WorkspaceManagerError as error:
                    await repository.delete("session", record.owner_id)
                    raise HTTPException(status_code=400, detail=str(error)) from error
            return _recordResponse(record, False, model_catalog)
        # SessionManager.new() validates that the workspace path is an
        # existing directory — a session can never exist without one.
        try:
            selection = (
                model_catalog.validateSelection(req.model_selection)
                if model_catalog is not None and req.model_selection is not None
                else req.model_selection
            )
            session = session_manager.new(req.workspace, req.title, selection)
        except ModelCatalogError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except SessionStoreError as e:
            raise HTTPException(status_code=500, detail=f"Failed to persist session: {e}")
        # Bind the workspace in-memory so tools can resolve paths immediately.
        if workspace_manager is not None:
            try:
                workspace_manager.bindWorkspace(session.sessionId, session.workspacePath)
            except WorkspaceManagerError as e:
                raise HTTPException(status_code=400, detail=str(e))
        return _toResponse(session, model_catalog=model_catalog)

    @router.get("/{session_id}", response_model=SessionResponse)
    async def getSession(session_id: str) -> SessionResponse:
        if repository is not None:
            record = await repository.get("session", session_id)
            if record is None:
                raise HTTPException(status_code=404, detail="Session not found")
            return _recordResponse(record, True, model_catalog)
        # loadOrGet: read-only, does not hijack the global current-session pointer.
        session = session_manager.loadOrGet(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return _toResponse(session, include_messages=True, model_catalog=model_catalog)

    @router.delete("/{session_id}")
    async def deleteSession(session_id: str) -> dict[str, bool]:
        if repository is not None:
            if pydantic_runner is not None and pydantic_runner.isBusy("session", session_id):
                raise HTTPException(status_code=409, detail="Cannot delete a running Session")
            if not await repository.delete("session", session_id):
                raise HTTPException(status_code=404, detail="Session not found")
            session_manager.deleteLegacy(session_id)
            return {"ok": True}
        if agent_runtime is not None and agent_runtime.isOwnerBusy(session_id):
            raise HTTPException(status_code=409, detail="Cannot delete a running Session")
        if not session_manager.delete(session_id):
            raise HTTPException(status_code=404, detail="Session not found")
        session_manager.saveAll()
        return {"ok": True}

    @router.patch("/{session_id}", response_model=SessionResponse)
    async def updateSession(session_id: str, req: SessionUpdateRequest) -> SessionResponse:
        if repository is not None:
            record = await repository.get("session", session_id)
            if record is None:
                raise HTTPException(status_code=404, detail="Session not found")
            if pydantic_runner is not None and req.model_selection is not None and pydantic_runner.isBusy("session", session_id):
                raise HTTPException(status_code=409, detail="Cannot switch model while this Session is running")
            selection = None
            if req.model_selection is not None:
                selection = (
                    model_catalog.validateSelection(req.model_selection)
                    if model_catalog is not None else req.model_selection
                )
            title = record.title
            if req.title is not None:
                title = req.title.strip()
                if not title:
                    raise HTTPException(status_code=400, detail="Title must not be empty")
                if any(item.title == title and item.owner_id != session_id for item in await repository.list("session")):
                    raise HTTPException(status_code=409, detail="A Session with this title already exists")
            updated = record.model_copy(update={
                "title": title,
                "model_selection": (
                    selection.model_dump(mode="json")
                    if selection is not None else record.model_selection
                ),
            }, deep=True)
            try:
                updated = await repository.update(updated, record.version)
            except Exception as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            return _recordResponse(updated, False, model_catalog)
        session = session_manager.loadOrGet(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        if req.model_selection is not None and agent_runtime is not None and agent_runtime.isOwnerBusy(session_id):
            raise HTTPException(status_code=409, detail="Cannot switch model while this Session is running")
        try:
            selection = None
            if req.model_selection is not None:
                selection = (
                    model_catalog.validateSelection(req.model_selection)
                    if model_catalog is not None else req.model_selection
                )
            clean_title = None
            if req.title is not None:
                clean_title = req.title.strip()
                if not clean_title:
                    raise HTTPException(status_code=400, detail="Title must not be empty")
                if any(item.sessionId != session_id and item.title == clean_title for item in session_manager.list()):
                    raise HTTPException(status_code=409, detail="A Session with this title already exists")
            updated = session_manager.updateMetadata(
                session_id, title=clean_title, model_selection=selection
            )
            if updated is None:
                raise HTTPException(status_code=404, detail="Session not found")
            session = updated
        except ModelCatalogError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except SessionStoreError as e:
            raise HTTPException(status_code=500, detail=f"Failed to persist Session: {e}") from e
        return _toResponse(session, model_catalog=model_catalog)

    return router
