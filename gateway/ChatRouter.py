from fastapi import APIRouter, HTTPException

from agent.chats.ChatManager import ChatManager
from agent.chats.ChatStore import ChatStoreError
from gateway.GatewaySchemas import (
    ChatCreateRequest,
    ChatRecordResponse,
    ChatUpdateRequest,
)
from gateway.SessionRouter import serializeMessage


def _toResponse(chat, include_messages: bool = False) -> ChatRecordResponse:
    return ChatRecordResponse(
        chat_id=chat.chat_id,
        title=chat.title,
        approval_mode=chat.approval_mode,
        created_at=chat.created_at.isoformat(),
        updated_at=chat.updated_at.isoformat(),
        message_count=len(chat.conversation.getMessages()),
        compacted_up_to=chat.compacted_up_to,
        messages=[
            serializeMessage(message)
            for message in chat.conversation.getMessages()
        ] if include_messages else [],
    )


def createChatRouter(chat_manager: ChatManager) -> APIRouter:
    router = APIRouter(prefix="/chats", tags=["chats"])

    @router.get("", response_model=list[ChatRecordResponse])
    async def listChats() -> list[ChatRecordResponse]:
        return [_toResponse(chat) for chat in chat_manager.list()]

    @router.post("", response_model=ChatRecordResponse)
    async def createChat(req: ChatCreateRequest) -> ChatRecordResponse:
        try:
            return _toResponse(chat_manager.new(req.title))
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
        return _toResponse(chat, include_messages=True)

    @router.patch("/{chat_id}", response_model=ChatRecordResponse)
    async def updateChat(
        chat_id: str,
        req: ChatUpdateRequest,
    ) -> ChatRecordResponse:
        try:
            if not chat_manager.rename(chat_id, req.title):
                raise HTTPException(status_code=404, detail="Chat not found")
        except ChatStoreError as error:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to persist chat: {error}",
            ) from error
        chat = chat_manager.loadOrGet(chat_id)
        if chat is None:
            raise HTTPException(status_code=404, detail="Chat not found")
        return _toResponse(chat)

    @router.delete("/{chat_id}")
    async def deleteChat(chat_id: str) -> dict[str, bool]:
        if not chat_manager.delete(chat_id):
            raise HTTPException(status_code=404, detail="Chat not found")
        chat_manager.saveAll()
        return {"ok": True}

    return router
