"""Gateway ask_user router.

- /asks: list pending agent->user questions and collect the user's answer
  (POST /asks/{id}/answer).

The Gateway only displays asks and records the user's answer; the suspended
runtime thread polls the file store and resumes once the answer lands (HTTP
writes state; the blocked thread polls it — same transport as /approvals).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.ask.AskManager import AskManager


class AnswerPayload(BaseModel):
    answer: str


def createAskRouter(ask_manager: AskManager) -> APIRouter:
    router = APIRouter(prefix="/asks", tags=["asks"])

    @router.get("")
    async def listAsks() -> list[dict[str, Any]]:
        return [ask.toDict() for ask in ask_manager.listPending()]

    @router.get("/{ask_id}")
    async def getAsk(ask_id: str) -> dict[str, Any]:
        ask = ask_manager.get(ask_id)
        if ask is None:
            raise HTTPException(status_code=404, detail="Ask not found")
        return ask.toDict()

    @router.post("/{ask_id}/answer")
    async def answer(ask_id: str, payload: AnswerPayload) -> dict[str, Any]:
        try:
            ask = ask_manager.answer(ask_id, payload.answer)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if ask is None:
            raise HTTPException(status_code=404, detail="Ask not found")
        return ask.toDict()

    return router
