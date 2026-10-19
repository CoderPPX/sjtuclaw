"""Repository-only session CRUD and one-way native-history projection."""
from __future__ import annotations

from agent.UserMessages import LocalizedText
import asyncio
from contextlib import AsyncExitStack
from typing import Any
from fastapi import APIRouter, HTTPException
from agent.conversations.ConversationService import ConversationService
from agent.conversations.ConversationRepository import ConversationConflictError
from agent.conversations.HistoryCodec import historyToMessages
from agent.runtime.RunRegistry import OwnerBusyError
from agent.providers.ModelCatalog import ModelCatalogError
from agent.workspace.WorkspaceManager import WorkspaceManagerError
from gateway.GatewaySchemas import SessionCreateRequest, SessionUpdateRequest, SessionResponse


def _recordResponse(record: Any, include_messages: bool, model_catalog: Any) -> SessionResponse:
    selection, available = record.model_selection, True
    if model_catalog is not None:
        try:
            selection = model_catalog.resolve(selection or model_catalog.defaultSelection).selection
        except ModelCatalogError:
            available = False
    return SessionResponse(session_id=record.owner_id, title=record.title, workspace=record.workspace_path or "",
        approval_mode=record.approval_mode, model_selection=selection, model_available=available,
        created_at=record.created_at.isoformat(), updated_at=record.updated_at.isoformat(),
        message_count=len(record.history), compacted_up_to=record.compacted_up_to,
        messages=historyToMessages(record.history) if include_messages else [])


def createSessionRouter(service: ConversationService, runner: Any, *, model_catalog: Any = None, workspace_manager: Any = None) -> APIRouter:
    repository = service.repository
    router = APIRouter(prefix="/sessions", tags=["sessions"])

    @router.get("", response_model=list[SessionResponse])
    async def listSessions() -> list[SessionResponse]:
        return [_recordResponse(record, False, model_catalog) for record in await repository.list("session")]

    @router.post("", response_model=SessionResponse)
    async def createSession(req: SessionCreateRequest) -> SessionResponse:
        try:
            selection = model_catalog.validateSelection(req.model_selection) if model_catalog is not None and req.model_selection is not None else req.model_selection
            record = await asyncio.to_thread(service.new, req.title, workspace_path=req.workspace, model_selection=selection)
        except (ValueError, ModelCatalogError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ConversationConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if workspace_manager is not None:
            try:
                await asyncio.to_thread(workspace_manager.bindWorkspace, record.owner_id, record.workspace_path)
            except WorkspaceManagerError as error:
                await repository.delete("session", record.owner_id)
                raise HTTPException(status_code=400, detail=str(error)) from error
        return _recordResponse(record, False, model_catalog)

    @router.get("/{session_id}", response_model=SessionResponse)
    async def getSession(session_id: str) -> SessionResponse:
        record = await repository.get("session", session_id)
        if record is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.conversationNotFound', "Session not found"))
        return _recordResponse(record, True, model_catalog)

    @router.patch("/{session_id}", response_model=SessionResponse)
    async def updateSession(session_id: str, req: SessionUpdateRequest) -> SessionResponse:
        record = await repository.get("session", session_id)
        if record is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.conversationNotFound', "Session not found"))
        if req.model_selection is not None and runner.isBusy("session", session_id):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.modelBusy', "Cannot switch model while running"))
        try:
            async with AsyncExitStack() as mutations:
                if req.model_selection is not None:
                    await mutations.enter_async_context(runner.ownerMutation("session", session_id))
                if req.title is not None:
                    title = req.title.strip()
                    if not title:
                        raise ValueError(LocalizedText('errors.titleRequired', "Title must not be empty"))
                    if any(item.owner_id != session_id and item.title == title for item in await repository.list("session")):
                        raise HTTPException(status_code=409, detail=LocalizedText('errors.titleUsed', "Title is already in use"))
                    record.title = title
                if req.model_selection is not None:
                    selection = model_catalog.validateSelection(req.model_selection) if model_catalog is not None else req.model_selection
                    record.model_selection = selection.model_dump(mode="json")
                record = await repository.updateMetadata("session", session_id, title=record.title if req.title is not None else None,
                    model_selection=record.model_selection if req.model_selection is not None else None)
                if record is None:
                    raise HTTPException(status_code=404, detail=LocalizedText("errors.conversationNotFound", "Conversation not found"))
        except (ValueError, ModelCatalogError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except OwnerBusyError as error:
            raise HTTPException(status_code=409, detail=LocalizedText("errors.modelBusy", "Conversation is busy")) from error
        except ConversationConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return _recordResponse(record, False, model_catalog)

    @router.delete("/{session_id}")
    async def deleteSession(session_id: str) -> dict[str, bool]:
        if runner.isBusy("session", session_id):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.deleteBusy', "Cannot delete a running Session"))
        try:
            deleted = await runner.deleteOwner(service, session_id)
        except OwnerBusyError as error:
            raise HTTPException(status_code=409, detail=LocalizedText("errors.deleteBusy", "Conversation is busy")) from error
        if not deleted:
            raise HTTPException(status_code=404, detail=LocalizedText("errors.conversationNotFound", "Conversation not found"))
        return {"ok": True}
    return router
