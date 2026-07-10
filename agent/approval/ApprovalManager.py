from datetime import datetime, timedelta, timezone
import time
from typing import Any

from agent.approval.ApprovalRequest import ApprovalRequest
from agent.approval.ApprovalStore import ApprovalStore
from agent.tools.ToolDefinition import SAFETY_READ_ONLY


class ApprovalManager:
    """Manages tool approval lifecycle.

    Approval is driven by ToolDefinition.safety_level (README §5.3/§8.5), the
    single source of truth: read_only tools execute directly; write/shell tools
    go through approval.

    In CLI mode: requests user confirmation via input().
    In Gateway mode: saves request and returns pending status.
    """

    def __init__(self, timeout_seconds: int = 300) -> None:
        self._store: ApprovalStore = ApprovalStore()
        self._interactive: bool = True  # CLI mode by default
        self._timeout_seconds: int = timeout_seconds

    @property
    def interactive(self) -> bool:
        return self._interactive

    @interactive.setter
    def interactive(self, value: bool) -> None:
        self._interactive = value

    @property
    def timeout_seconds(self) -> int:
        return self._timeout_seconds

    def requiresApproval(self, safety_level: str) -> bool:
        """Whether a tool with this safety_level needs approval.

        read_only -> no approval; write/shell -> approval. Driven by
        ToolDefinition.safety_level (single source of truth, README §5.3/§8.5).
        """
        return safety_level != SAFETY_READ_ONLY

    def expireDue(self) -> int:
        """Mark pending approvals older than the timeout as expired.

        Returns the number of approvals newly expired. Called lazily before
        listing/querying so timeout is enforced without a background thread.
        """
        if self._timeout_seconds <= 0:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=self._timeout_seconds)
        n = 0
        for approval in self._store.listPending():
            if approval.created_at < cutoff:
                approval.status = "expired"
                self._store.save(approval)
                n += 1
        return n

    def createApproval(
        self,
        session_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> ApprovalRequest:
        """Create a new approval request."""
        approval = ApprovalRequest(
            session_id=session_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            arguments=arguments,
        )
        self._store.save(approval)

        if self._interactive:
            # CLI: sync approval
            try:
                user_input = input(f"Approve {tool_name}? [y/N] ").strip().lower()
                if user_input in ("y", "yes"):
                    approval.status = "approved"
                else:
                    approval.status = "rejected"
                    approval.reason = "rejected by user"
            except (EOFError, KeyboardInterrupt):
                approval.status = "rejected"
                approval.reason = "no input"
        # Gateway mode: stays pending, returns to caller

        self._store.save(approval)
        return approval

    def approve(self, approval_id: str) -> ApprovalRequest | None:
        approval = self._store.load(approval_id)
        if approval is None:
            return None
        approval.status = "approved"
        self._store.save(approval)
        return approval

    def reject(self, approval_id: str, reason: str = "") -> ApprovalRequest | None:
        approval = self._store.load(approval_id)
        if approval is None:
            return None
        approval.status = "rejected"
        approval.reason = reason
        self._store.save(approval)
        return approval

    def waitForDecision(self, approval_id: str, poll_interval: float = 0.3) -> ApprovalRequest | None:
        """Block until an approval leaves 'pending' (approved/rejected/expired).

        Used in Gateway (web) mode: the agent loop blocks here while the user
        decides via /approvals/{id}/approve|reject. expireDue is polled so the
        timeout (default 300s) eventually expires an unanswered request.
        Returns the (now-decided) approval, or None if it vanished.
        """
        while True:
            self.expireDue()
            approval = self._store.load(approval_id)
            if approval is None or approval.status != "pending":
                return approval
            time.sleep(poll_interval)

    def markExecuted(self, approval_id: str) -> None:
        """Record that an approved tool actually ran, so no phantom 'pending'
        survives a restart (README §8.5)."""
        approval = self._store.load(approval_id)
        if approval is None:
            return
        approval.status = "executed"
        self._store.save(approval)

    def get(self, approval_id: str) -> ApprovalRequest | None:
        self.expireDue()
        return self._store.load(approval_id)

    def listPending(self) -> list[ApprovalRequest]:
        self.expireDue()
        return self._store.listPending()

    def listAll(self) -> list[ApprovalRequest]:
        self.expireDue()
        return self._store.listAll()

    def deleteForSession(self, session_id: str) -> None:
        """Remove all approvals for a session (cascade on session delete)."""
        self._store.deleteForSession(session_id)
