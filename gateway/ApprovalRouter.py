"""Gateway approval router - exposes pending approvals and collects user
decisions (approve / reject-with-reason).

The Gateway only displays approvals and records the user's decision; it never
executes tools (README §8.6).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.approval.ApprovalManager import ApprovalManager


class RejectPayload(BaseModel):
    reason: str = ""


def createApprovalRouter(approval_manager: ApprovalManager) -> APIRouter:
    router = APIRouter(prefix="/approvals", tags=["approvals"])

    @router.get("")
    async def listApprovals() -> list[dict[str, Any]]:
        return [a.toDict() for a in approval_manager.listAll()]

    @router.get("/{approval_id}")
    async def getApproval(approval_id: str) -> dict[str, Any]:
        a = approval_manager.get(approval_id)
        if a is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    @router.post("/{approval_id}/approve")
    async def approve(approval_id: str) -> dict[str, Any]:
        a = approval_manager.approve(approval_id)
        if a is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    @router.post("/{approval_id}/reject")
    async def reject(approval_id: str, payload: RejectPayload) -> dict[str, Any]:
        a = approval_manager.reject(approval_id, payload.reason)
        if a is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    return router
