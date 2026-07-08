from typing import Any

from agent.approval.ApprovalRequest import ApprovalRequest
from agent.approval.ApprovalStore import ApprovalStore


class ApprovalManager:
    """Manages tool approval lifecycle.

    Tools that modify the environment require approval:
    create_file, overwrite_file, edit_file, new_shell, run_command and
    copy_attachment_to_workspace. Read-only tools (read_file, search_file,
    get_workspace) and create_download execute directly.

    In CLI mode: requests user confirmation via input().
    In Gateway mode: saves request and returns pending status.
    """

    def __init__(self) -> None:
        self._store: ApprovalStore = ApprovalStore()
        self._interactive: bool = True  # CLI mode by default

    @property
    def interactive(self) -> bool:
        return self._interactive

    @interactive.setter
    def interactive(self, value: bool) -> None:
        self._interactive = value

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
            except (EOFError, KeyboardInterrupt):
                approval.status = "rejected"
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

    def reject(self, approval_id: str) -> ApprovalRequest | None:
        approval = self._store.load(approval_id)
        if approval is None:
            return None
        approval.status = "rejected"
        self._store.save(approval)
        return approval

    def get(self, approval_id: str) -> ApprovalRequest | None:
        return self._store.load(approval_id)

    def listPending(self) -> list[ApprovalRequest]:
        return self._store.listPending()
