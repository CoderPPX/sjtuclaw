from fastapi import APIRouter, HTTPException

from agent.chats.ChatManager import ChatManager
from agent.chats.ChatStore import ChatStoreError
from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError
from gateway.GatewaySchemas import (
    ChatCreateRequest,
    ChatRecordResponse,
    ChatUpdateRequest,
)
from gateway.SessionRouter import serializeMessage


def _toResponse(
    chat, include_messages: bool = False,
    model_catalog: ModelCatalog | None = None,
) -> ChatRecordResponse:
    selection = chat.modelSelection
    available = True
    if model_catalog is not None:
        selection = selection or model_catalog.defaultSelection
        try:
            selection = model_catalog.resolve(selection).selection
        except ModelCatalogError:
            available = False
    return ChatRecordResponse(
        chat_id=chat.chatId,
        title=chat.title,
        approval_mode=chat.approvalMode,
        model_selection=selection,
        model_available=available,
        created_at=chat.createdAt.isoformat(),
        updated_at=chat.updatedAt.isoformat(),
        message_count=len(chat.conversation.getMessages()),
        compacted_up_to=chat.compactedUpTo,
        messages=[
            serializeMessage(message)
            for message in chat.conversation.getMessages()
        ] if include_messages else [],
    )


def createChatRouter(
    chat_manager: ChatManager,
    model_catalog: ModelCatalog | None = None,
    agent_runtime=None,
) -> APIRouter:
    router = APIRouter(prefix="/chats", tags=["chats"])

    @router.get("", response_model=list[ChatRecordResponse])
    async def listChats() -> list[ChatRecordResponse]:
        return [_toResponse(chat, model_catalog=model_catalog) for chat in chat_manager.list()]

    @router.post("", response_model=ChatRecordResponse)
    async def createChat(req: ChatCreateRequest) -> ChatRecordResponse:
        try:
            selection = (
                model_catalog.validateSelection(req.model_selection)
                if model_catalog is not None and req.model_selection is not None
                else req.model_selection
            )
            return _toResponse(
                chat_manager.new(req.title, selection), model_catalog=model_catalog
            )
        except ModelCatalogError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ChatStoreError as error:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to persist chat: {error}",
            ) from error

    @router.get("/{chat_id}", response_model=ChatRecordResponse)
    async def getChat(chat_id: str) -> ChatRecordResponse:
        chat = chat_manager.loadOrGet(chat_id)
        if chat is None:
            raise HTTPException(status_code=404, detail="Chat not found")
        return _toResponse(chat, include_messages=True, model_catalog=model_catalog)

    @router.patch("/{chat_id}", response_model=ChatRecordResponse)
    async def updateChat(
        chat_id: str,
        req: ChatUpdateRequest,
    ) -> ChatRecordResponse:
        chat = chat_manager.loadOrGet(chat_id)
        if chat is None:
            raise HTTPException(status_code=404, detail="Chat not found")
        if req.model_selection is not None and agent_runtime is not None and agent_runtime.isOwnerBusy(chat_id):
            raise HTTPException(status_code=409, detail="Cannot switch model while this Chat is running")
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
                if any(item.chatId != chat_id and item.title == clean_title for item in chat_manager.list()):
                    raise HTTPException(status_code=409, detail="A Chat with this title already exists")
            updated = chat_manager.updateMetadata(
                chat_id, title=clean_title, model_selection=selection
            )
            if updated is None:
                raise HTTPException(status_code=404, detail="Chat not found")
            chat = updated
        except ModelCatalogError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ChatStoreError as error:
            raise HTTPException(status_code=500, detail=f"Failed to persist Chat: {error}") from error
        return _toResponse(chat, model_catalog=model_catalog)

    @router.delete("/{chat_id}")
    async def deleteChat(chat_id: str) -> dict[str, bool]:
        if not chat_manager.delete(chat_id):
            raise HTTPException(status_code=404, detail="Chat not found")
        chat_manager.saveAll()
        return {"ok": True}

    return router
