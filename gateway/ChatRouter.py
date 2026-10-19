"""Repository-only chat CRUD and one-way native-history projection."""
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
from gateway.GatewaySchemas import ChatCreateRequest, ChatUpdateRequest, ChatRecordResponse


def _recordResponse(record: Any, include_messages: bool, model_catalog: Any) -> ChatRecordResponse:
    selection, available = record.model_selection, True
    if model_catalog is not None:
        try:
            selection = model_catalog.resolve(selection or model_catalog.defaultSelection).selection
        except ModelCatalogError:
            available = False
    return ChatRecordResponse(chat_id=record.owner_id, title=record.title,
        approval_mode=record.approval_mode, model_selection=selection, model_available=available,
        created_at=record.created_at.isoformat(), updated_at=record.updated_at.isoformat(),
        message_count=len(record.history), compacted_up_to=record.compacted_up_to,
        messages=historyToMessages(record.history) if include_messages else [])


def createChatRouter(service: ConversationService, runner: Any, *, model_catalog: Any = None, workspace_manager: Any = None) -> APIRouter:
    repository = service.repository
    router = APIRouter(prefix="/chats", tags=["chats"])

    @router.get("", response_model=list[ChatRecordResponse])
    async def listChats() -> list[ChatRecordResponse]:
        return [_recordResponse(record, False, model_catalog) for record in await repository.list("chat")]

    @router.post("", response_model=ChatRecordResponse)
    async def createChat(req: ChatCreateRequest) -> ChatRecordResponse:
        try:
            selection = model_catalog.validateSelection(req.model_selection) if model_catalog is not None and req.model_selection is not None else req.model_selection
            record = await asyncio.to_thread(service.new, req.title,  model_selection=selection)
        except (ValueError, ModelCatalogError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ConversationConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

        return _recordResponse(record, False, model_catalog)

    @router.get("/{chat_id}", response_model=ChatRecordResponse)
    async def getChat(chat_id: str) -> ChatRecordResponse:
        record = await repository.get("chat", chat_id)
        if record is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.conversationNotFound', "Chat not found"))
        return _recordResponse(record, True, model_catalog)

    @router.patch("/{chat_id}", response_model=ChatRecordResponse)
    async def updateChat(chat_id: str, req: ChatUpdateRequest) -> ChatRecordResponse:
        record = await repository.get("chat", chat_id)
        if record is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.conversationNotFound', "Chat not found"))
        if req.model_selection is not None and runner.isBusy("chat", chat_id):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.modelBusy', "Cannot switch model while running"))
        try:
            async with AsyncExitStack() as mutations:
                if req.model_selection is not None:
                    await mutations.enter_async_context(runner.ownerMutation("chat", chat_id))
                if req.title is not None:
                    title = req.title.strip()
                    if not title:
                        raise ValueError(LocalizedText('errors.titleRequired', "Title must not be empty"))
                    if any(item.owner_id != chat_id and item.title == title for item in await repository.list("chat")):
                        raise HTTPException(status_code=409, detail=LocalizedText('errors.titleUsed', "Title is already in use"))
                    record.title = title
                if req.model_selection is not None:
                    selection = model_catalog.validateSelection(req.model_selection) if model_catalog is not None else req.model_selection
                    record.model_selection = selection.model_dump(mode="json")
                record = await repository.updateMetadata("chat", chat_id, title=record.title if req.title is not None else None,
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

    @router.delete("/{chat_id}")
    async def deleteChat(chat_id: str) -> dict[str, bool]:
        if runner.isBusy("chat", chat_id):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.deleteBusy', "Cannot delete a running Chat"))
        try:
            deleted = await runner.deleteOwner(service, chat_id)
        except OwnerBusyError as error:
            raise HTTPException(status_code=409, detail=LocalizedText("errors.deleteBusy", "Conversation is busy")) from error
        if not deleted:
            raise HTTPException(status_code=404, detail=LocalizedText("errors.conversationNotFound", "Conversation not found"))
        return {"ok": True}
    return router
