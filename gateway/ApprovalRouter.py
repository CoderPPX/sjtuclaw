"""Gateway approval + permissions routers.

- /approvals: list pending/decided approvals and collect user decisions
  (approve / reject-with-reason).
- /approvals/rules: add an allow/deny rule (Phase 2 "always allow").
- /permissions: read the current mode + rules; switch the mode.

The Gateway only displays approvals, records the user's decision, and manages
permission policy; it never executes tools (README §8.6).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.approval.ApprovalManager import ApprovalManager


class RejectPayload(BaseModel):
    reason: str = ""


class RulePayload(BaseModel):
    kind: str          # "allow" or "deny"
    tool: str
    pattern: str
    scope: str = "persistent"  # "persistent" (saved to config) or "session"


class ModePayload(BaseModel):
    mode: str          # ask / accept_edits / plan / full


def createApprovalRouter(
    approval_manager: ApprovalManager,
    interaction_broker=None,
) -> APIRouter:
    router = APIRouter(prefix="/approvals", tags=["approvals"])

    @router.get("")
    async def listApprovals() -> list[dict[str, Any]]:
        result = [a.toDict() for a in approval_manager.listAll()]
        if interaction_broker is not None:
            for interaction in await interaction_broker.pending():
                if interaction.kind == "approval":
                    result.append({
                        "approval_id": interaction.interaction_id,
                        "session_id": interaction.run_id,
                        "tool_call_id": interaction.tool_call_id,
                        "tool_name": interaction.payload.get("tool_name", ""),
                        "arguments": interaction.payload.get("arguments", {}),
                        "status": "pending",
                        "reason": "",
                        "resolved_by": "",
                    })
        return result

    @router.get("/{approval_id}")
    async def getApproval(approval_id: str) -> dict[str, Any]:
        a = approval_manager.get(approval_id)
        if a is None:
            if interaction_broker is not None:
                for interaction in await interaction_broker.pending():
                    if interaction.interaction_id == approval_id and interaction.kind == "approval":
                        return {
                            "approval_id": approval_id,
                            "tool_call_id": interaction.tool_call_id,
                            "tool_name": interaction.payload.get("tool_name", ""),
                            "arguments": interaction.payload.get("arguments", {}),
                            "status": "pending",
                        }
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    @router.post("/{approval_id}/approve")
    async def approve(approval_id: str) -> dict[str, Any]:
        a = approval_manager.approve(approval_id)
        if a is None:
            if interaction_broker is not None and await interaction_broker.resolve(
                approval_id, {"approved": True}
            ):
                return {"approval_id": approval_id, "status": "approved"}
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    @router.post("/{approval_id}/reject")
    async def reject(approval_id: str, payload: RejectPayload) -> dict[str, Any]:
        a = approval_manager.reject(approval_id, payload.reason)
        if a is None:
            if interaction_broker is not None and await interaction_broker.resolve(
                approval_id,
                {"approved": False, "reason": payload.reason},
            ):
                return {
                    "approval_id": approval_id,
                    "status": "rejected",
                    "reason": payload.reason,
                }
            raise HTTPException(status_code=404, detail="Approval not found")
        return a.toDict()

    @router.post("/rules")
    async def addRule(payload: RulePayload) -> dict[str, Any]:
        """Add an allow/deny rule (Phase 2). Persistent rules are saved to
        config/permissions.json; session rules are in-memory only."""
        try:
            if payload.kind == "allow":
                rule = approval_manager.addAllowRule(payload.tool, payload.pattern, payload.scope)
            elif payload.kind == "deny":
                rule = approval_manager.addDenyRule(payload.tool, payload.pattern, payload.scope)
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"invalid kind '{payload.kind}' (expected 'allow' or 'deny')",
                )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True, "rule": rule.toDict()}

    return router


def createPermissionsRouter(approval_manager: ApprovalManager) -> APIRouter:
    """Phase 2: read/switch the permission mode and inspect rules."""
    router = APIRouter(prefix="/permissions", tags=["permissions"])

    @router.get("")
    async def getPermissions() -> dict[str, Any]:
        return approval_manager.permissionsSnapshot()

    @router.put("/mode")
    async def setMode(payload: ModePayload) -> dict[str, Any]:
        """Switch the permission mode (session-level override; not persisted)."""
        try:
            approval_manager.setPermissionMode(payload.mode)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return approval_manager.permissionsSnapshot()

    return router
