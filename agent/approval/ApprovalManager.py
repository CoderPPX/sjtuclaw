from datetime import datetime, timedelta, timezone
from typing import Any

from agent.approval.ApprovalRequest import ApprovalRequest
from agent.approval.ApprovalStore import ApprovalStore


class ApprovalManager:
    """Manages tool approval lifecycle.

    Tools that modify the environment require approval:
    create_file, overwrite_file, edit_file, new_shell, run_command and
    copy_attachment_to_workspace. Read-only tools (read_file, search_file,
    get_workspace, current_time, list_dir) and create_download execute directly.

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

    def requiresApproval(self, tool_name: str) -> bool:
        """Check if a tool requires approval."""
        # Read-only / non-mutating tools execute directly; everything that
        # writes to the workspace or runs a command goes through approval.
        approved_direct = [
            "echo", "get_workspace", "select_skill",
            "current_time", "list_dir",
            "read_file", "search_file", "create_download",
        ]
        return tool_name not in approved_direct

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

    def get(self, approval_id: str) -> ApprovalRequest | None:
        self.expireDue()
        return self._store.load(approval_id)

    def listPending(self) -> list[ApprovalRequest]:
        self.expireDue()
        return self._store.listPending()

    def listAll(self) -> list[ApprovalRequest]:
        self.expireDue()
        return self._store.listAll()
