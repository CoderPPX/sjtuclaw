"""Native interaction decisions and the independent permission rule service."""

from agent.UserMessages import LocalizedText
from typing import Any, Literal
import asyncio
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from agent.approval.PermissionRules import PermissionRules
from agent.approval.InteractionBroker import InteractionBroker
from gateway.InteractionResponses import interactionResponse

class RejectPayload(BaseModel):
    reason: str = ""

class RulePayload(BaseModel):
    kind: Literal["allow", "deny"]
    tool: str
    pattern: str
    scope: Literal["persistent", "session"] = "persistent"

class ModePayload(BaseModel):
    mode: Literal["ask", "accept_edits", "plan", "full"]


def createApprovalRouter(rules: PermissionRules, broker: InteractionBroker, repository: Any) -> APIRouter:
    router = APIRouter(prefix="/approvals", tags=["approvals"])

    @router.get("")
    async def listApprovals() -> list[dict[str, Any]]:
        return [interactionResponse(item) for item in await repository.listInteractions("approval")]

    @router.get("/{approval_id}")
    async def getApproval(approval_id: str) -> dict[str, Any]:
        for item in await repository.listInteractions("approval"):
            if item["interaction_id"] == approval_id:
                return interactionResponse(item)
        raise HTTPException(status_code=404, detail=LocalizedText('errors.approvalNotFound', "Approval not found"))

    async def decide(approval_id: str, approved: bool, reason: str = "") -> dict[str, Any]:
        if await broker.get(approval_id, "approval") is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.approvalEnded', "Approval is no longer pending"))
        if not await broker.resolve(approval_id, {"approved": approved, "reason": reason}):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.approvalEnded', "Approval already resolved"))
        return {"approval_id": approval_id, "status": "approved" if approved else "rejected", "reason": reason}

    @router.post("/{approval_id}/approve")
    async def approve(approval_id: str) -> dict[str, Any]:
        return await decide(approval_id, True)

    @router.post("/{approval_id}/reject")
    async def reject(approval_id: str, payload: RejectPayload) -> dict[str, Any]:
        return await decide(approval_id, False, payload.reason)

    @router.post("/rules")
    async def addRule(payload: RulePayload) -> dict[str, Any]:
        try:
            rule = await asyncio.to_thread(rules.addRule, payload.kind, payload.tool, payload.pattern, payload.scope)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except OSError as error:
            raise HTTPException(status_code=500, detail=LocalizedText('errors.permissionSave', "Failed to save permission rule")) from error
        return {"ok": True, "rule": rule.toDict()}
    return router


def createPermissionsRouter(rules: PermissionRules) -> APIRouter:
    router = APIRouter(prefix="/permissions", tags=["permissions"])
    @router.get("")
    async def getPermissions() -> dict[str, Any]:
        return rules.permissionsSnapshot()
    @router.put("/mode")
    async def setMode(payload: ModePayload) -> dict[str, Any]:
        rules.setPermissionMode(payload.mode)
        return rules.permissionsSnapshot()
    return router
