"""Answer native pending questions; there is no file polling transport."""

from agent.UserMessages import LocalizedText
from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from agent.approval.InteractionBroker import InteractionBroker
from gateway.InteractionResponses import interactionResponse

class AnswerPayload(BaseModel):
    answer: str


def createAskRouter(broker: InteractionBroker, repository: Any) -> APIRouter:
    router = APIRouter(prefix="/asks", tags=["asks"])
    @router.get("")
    async def listAsks() -> list[dict[str, Any]]:
        return [interactionResponse(item) for item in await repository.listInteractions("ask_user") if item["status"] == "pending"]
    @router.get("/{ask_id}")
    async def getAsk(ask_id: str) -> dict[str, Any]:
        for item in await repository.listInteractions("ask_user"):
            if item["interaction_id"] == ask_id:
                return interactionResponse(item)
        raise HTTPException(status_code=404, detail=LocalizedText('errors.questionNotFound', "Ask not found"))
    @router.post("/{ask_id}/answer")
    async def answer(ask_id: str, payload: AnswerPayload) -> dict[str, Any]:
        item = await broker.get(ask_id, "ask_user")
        if item is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.questionEnded', "Question is no longer pending"))
        value = payload.answer.strip()
        if not value or (not item.payload.get("allow_chat", True) and value not in item.payload.get("options", [])):
            raise HTTPException(status_code=400, detail=LocalizedText('errors.invalidAnswer', "Invalid answer"))
        if not await broker.resolve(ask_id, value):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.questionEnded', "Question already answered"))
        return {"ask_id": ask_id, "status": "answered", "answer": value}
    return router
