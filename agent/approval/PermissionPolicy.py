from __future__ import annotations

from dataclasses import dataclass
import fnmatch
from typing import Any

from agent.approval.PermissionsConfig import (
    MODE_ACCEPT_EDITS,
    MODE_ASK,
    MODE_FULL,
    MODE_PLAN,
    PermissionsConfig,
    Rule,
    VALID_MODES,
)
from agent.approval.Safety import (
    SAFETY_EXTERNAL_WRITE,
    SAFETY_READ_ONLY,
    SAFETY_WORKSPACE_WRITE,
)


@dataclass(frozen=True)
class PermissionDecision:
    action: str  # allow | deny | approval
    reason: str = ""
    risk_hint: str = ""


class PermissionPolicy:
    """Pure owner-scoped permission decision; no IO or waiting."""

    def __init__(
        self,
        config: PermissionsConfig | None = None,
        session_allow: list[Rule] | None = None,
        session_deny: list[Rule] | None = None,
    ) -> None:
        self._config = config or PermissionsConfig()
        # Held by reference, not copied: PermissionRules appends session rules
        # to these very lists, and the reason it hands them over is so "always
        # allow this" applies to the next tool call in the same process.
        self._session_allow = session_allow if session_allow is not None else []
        self._session_deny = session_deny if session_deny is not None else []

    @property
    def approvalTimeout(self) -> int:
        """Seconds an unanswered approval stays open; <=0 waits forever."""
        return self._config.timeout_seconds

    def decide(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        safety: str,
        *,
        mode: str | None = None,
        require_confirm: bool = False,
    ) -> PermissionDecision:
        # An explicit deny is the user's strongest statement; it also covers
        # tools that declare themselves read-only.
        denied = self._match(tool_name, arguments, self._config.deny + self._session_deny)
        if denied:
            return PermissionDecision("deny", f"denied by rule: {denied.tool} {denied.pattern}")
        if safety == SAFETY_READ_ONLY:
            return PermissionDecision("allow", "read-only tool")
        current_mode = mode or self._config.mode
        if current_mode not in VALID_MODES:
            current_mode = MODE_ASK
        if current_mode == MODE_PLAN:
            return PermissionDecision("deny", "plan mode: execution disabled")
        if current_mode == MODE_FULL and not (
            safety == SAFETY_EXTERNAL_WRITE and require_confirm
        ):
            return PermissionDecision("allow", "auto-approved (mode: full)")

        allowed = self._match(tool_name, arguments, self._config.allow + self._session_allow)
        if allowed:
            return PermissionDecision("allow", f"auto-approved (rule: {allowed.tool} {allowed.pattern})")
        if current_mode == MODE_ACCEPT_EDITS and safety == SAFETY_WORKSPACE_WRITE:
            return PermissionDecision("allow", "auto-approved (mode: accept_edits)")
        return PermissionDecision("approval", "user approval required")

    def _match(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        rules: list[Rule],
    ) -> Rule | None:
        signature = self._signature(tool_name, arguments)
        for rule in rules:
            if rule.tool == tool_name and fnmatch.fnmatchcase(signature, rule.pattern):
                return rule
        return None

    @staticmethod
    def _signature(tool_name: str, arguments: dict[str, Any]) -> str:
        mapping = {
            "run_command": "command",
            "write_file": "path",
            "edit_file": "path",
            "copy_attachment_to_workspace": "target_path",
            "select_skill": "skill_name",
        }
        key = mapping.get(tool_name)
        return str(arguments.get(key, "")) if key else ""
