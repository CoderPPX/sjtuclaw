from datetime import datetime, timedelta, timezone
import fnmatch
import time
from pathlib import Path
from typing import Any

from agent.approval.ApprovalRequest import ApprovalRequest
from agent.approval.ApprovalStore import ApprovalStore
from agent.approval.PermissionsConfig import (
    PermissionsConfig, Rule, SCOPE_PERSISTENT, SCOPE_SESSION,
    MODE_ASK, MODE_ACCEPT_EDITS, MODE_PLAN, MODE_FULL, VALID_MODES,
    PERMISSIONS_PATH, savePermissionsConfig,
)
from agent.approval.Safety import (
    SAFETY_EXTERNAL_WRITE,
    SAFETY_READ_ONLY,
    SAFETY_WORKSPACE_WRITE,
)


class ApprovalManager:
    """Manages tool approval lifecycle.

    Approval is driven by ToolDefinition.safetyLevel (README §5.3/§8.5), the
    single source of truth: read_only tools execute directly; write/shell tools
    go through approval.

    Phase 2 adds a permission mode (ask/accept_edits/plan/full) and allow/deny
    rules (glob-matched per tool) that can auto-decide a request without
    prompting. Mode + persistent rules come from config/permissions.json
    (optional); mode is mutable at runtime (session-level override, not
    persisted); persistent rule additions are written back to the config.

    In CLI mode (interactive): requests user confirmation via input().
    In Gateway mode: saves request and returns pending status.
    """

    def __init__(
        self,
        timeout_seconds: int = 300,
        permissions_config: PermissionsConfig | None = None,
        config_path: Path = PERMISSIONS_PATH,
    ) -> None:
        self._store: ApprovalStore = ApprovalStore()
        self._interactive: bool = True  # CLI mode by default
        self._cfg: PermissionsConfig = permissions_config or PermissionsConfig()
        self._config_path: Path = config_path
        self._timeout_seconds: int = (
            permissions_config.timeout_seconds if permissions_config is not None else timeout_seconds
        )
        # Session-scoped rules (in-memory only, cleared on restart).
        self._session_allow: list[Rule] = []
        self._session_deny: list[Rule] = []

    # ── Mode + rules (Phase 2) ──────────────────────────────────────────────

    @property
    def permissionMode(self) -> str:
        return self._cfg.mode

    def setPermissionMode(self, mode: str) -> None:
        """Set the current permission mode (in-memory/session-level override;
        not persisted to config). Raises ValueError on an invalid mode."""
        if mode not in VALID_MODES:
            raise ValueError(f"Invalid permission mode '{mode}' (valid: {', '.join(VALID_MODES)})")
        self._cfg.mode = mode

    def _allowRules(self) -> list[Rule]:
        return self._cfg.allow + self._session_allow

    def _denyRules(self) -> list[Rule]:
        return self._cfg.deny + self._session_deny

    @property
    def sessionAllowRules(self) -> list[Rule]:
        """Live session rules for the async PydanticAI permission boundary."""
        return self._session_allow

    @property
    def sessionDenyRules(self) -> list[Rule]:
        """Live session rules for the async PydanticAI permission boundary."""
        return self._session_deny

    def addAllowRule(self, tool: str, pattern: str, scope: str = SCOPE_PERSISTENT) -> Rule:
        return self._addRule(self._cfg.allow, self._session_allow, tool, pattern, scope)

    def addDenyRule(self, tool: str, pattern: str, scope: str = SCOPE_PERSISTENT) -> Rule:
        return self._addRule(self._cfg.deny, self._session_deny, tool, pattern, scope)

    def _addRule(
        self, persistent: list[Rule], session: list[Rule],
        tool: str, pattern: str, scope: str,
    ) -> Rule:
        if scope not in (SCOPE_PERSISTENT, SCOPE_SESSION):
            raise ValueError(f"Invalid rule scope '{scope}'")
        if not tool or not pattern:
            raise ValueError("Rule requires non-empty tool and pattern")
        rule = Rule(tool=tool, pattern=pattern, scope=scope)
        if scope == SCOPE_PERSISTENT:
            persistent.append(rule)
            self._persistConfig()
        else:
            session.append(rule)
        return rule

    def _persistConfig(self) -> None:
        """Write mode + persistent rules back to config/permissions.json."""
        savePermissionsConfig(self._cfg, self._config_path)

    def permissionsSnapshot(self) -> dict[str, Any]:
        """Current mode + all rules (persistent + session) + timeout for the API."""
        return {
            "mode": self._cfg.mode,
            "valid_modes": list(VALID_MODES),
            "timeout_seconds": self._timeout_seconds,
            "allow": [r.toDict() for r in self._allowRules()],
            "deny": [r.toDict() for r in self._denyRules()],
        }

    def _signature(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """Canonical string a rule's pattern is glob-matched against."""
        if tool_name == "run_command":
            return str(arguments.get("command", ""))
        if tool_name in ("create_file", "overwrite_file", "edit_file"):
            return str(arguments.get("path", ""))
        if tool_name == "copy_attachment_to_workspace":
            return str(arguments.get("target_path", ""))
        if tool_name == "new_shell":
            return str(arguments.get("cwd", ""))
        if tool_name == "select_skill":
            return str(arguments.get("skill_name", ""))
        return ""

    def matchRule(self, tool_name: str, arguments: dict[str, Any], rules: list[Rule]) -> Rule | None:
        """First rule whose tool matches and whose pattern globs the signature."""
        sig = self._signature(tool_name, arguments)
        for rule in rules:
            if rule.tool == tool_name and fnmatch.fnmatchcase(sig, rule.pattern):
                return rule
        return None

    def _autoDecision(
        self, tool_name: str, arguments: dict[str, Any], safety: str,
        permission_mode: str | None = None,
        require_confirm: bool = False,
    ) -> tuple[str, str, str] | None:
        """Apply mode + rules. Returns (status, resolved_by, reason) for an
        auto-decision, or None if the request needs a user prompt.

        ``permission_mode`` binds a decision to its Session/Chat without
        mutating the process-wide fallback mode. This is required when owners
        run concurrently. Order (safety first): deny rules -> plan -> full ->
        allow rules -> accept_edits(workspace_write). 'ask' and unmatched
        requests fall through to None.

        ``require_confirm`` marks high-consequence external writes (posting,
        submitting homework): even ``full`` mode keeps prompting for those so
        an irreversible external action is never silently auto-approved.
        """
        mode = permission_mode or self._cfg.mode
        if mode not in VALID_MODES:
            mode = MODE_ASK
        rule = self.matchRule(tool_name, arguments, self._denyRules())
        if rule is not None:
            return ("rejected", "deny", f"denied by rule: {rule.tool} {rule.pattern}")
        if mode == MODE_PLAN:
            return ("rejected", "plan", "plan mode: execution disabled")
        if mode == MODE_FULL:
            if safety == SAFETY_EXTERNAL_WRITE and require_confirm:
                return None  # high-consequence external write: still prompt
            return ("approved", "auto:mode", "auto-approved (mode: full)")
        rule = self.matchRule(tool_name, arguments, self._allowRules())
        if rule is not None:
            return ("approved", "auto:rule", f"auto-approved (rule: {rule.tool} {rule.pattern})")
        if mode == MODE_ACCEPT_EDITS and safety == SAFETY_WORKSPACE_WRITE:
            # accept_edits only auto-approves LOCAL workspace edits, never
            # external writes (posting/submitting) or shell.
            return ("approved", "auto:mode", "auto-approved (mode: accept_edits)")
        return None

    # ── Original lifecycle ──────────────────────────────────────────────────

    @property
    def interactive(self) -> bool:
        return self._interactive

    @interactive.setter
    def interactive(self, value: bool) -> None:
        self._interactive = value

    @property
    def timeoutSeconds(self) -> int:
        return self._timeout_seconds

    def requiresApproval(self, safety_level: str) -> bool:
        """Whether a tool with this safety_level needs approval.

        read_only -> no approval; write/shell -> approval. Driven by
        ToolDefinition.safetyLevel (single source of truth, README §5.3/§8.5).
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
            if approval.createdAt < cutoff:
                approval.status = "expired"
                approval.resolvedBy = "timeout"
                self._store.save(approval)
                n += 1
        return n

    def decide(
        self,
        session_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        safety: str,
        permission_mode: str | None = None,
        require_confirm: bool = False,
    ) -> ApprovalRequest:
        """Create + decide an approval request (Phase 2 entry point).

        Applies the explicit context mode (or the process fallback) plus
        deny/allow rules first; if an auto-decision applies the request is
        recorded already-resolved (approved/rejected) with a reason and
        resolved_by. Otherwise it falls through to createApproval (which
        prompts inline in CLI mode, or stays pending in Gateway mode).

        ``require_confirm`` (from the tool's ToolDefinition) keeps high-
        consequence external writes prompting even in permissive modes.

        Returns the ApprovalRequest. status is one of:
        - "approved" (auto via rule/mode, or user-approved in interactive CLI)
        - "rejected" (auto via plan/deny, or user-rejected in interactive CLI)
        - "pending" (Gateway mode, awaiting user via /approvals API)
        """
        auto = self._autoDecision(
            tool_name,
            arguments,
            safety,
            permission_mode=permission_mode,
            require_confirm=require_confirm,
        )
        if auto is not None:
            status, resolved_by, reason = auto
            approval = ApprovalRequest(
                session_id=session_id, tool_call_id=tool_call_id,
                tool_name=tool_name, arguments=arguments,
                status=status, reason=reason, resolved_by=resolved_by,
            )
            self._store.save(approval)
            return approval
        return self.createApproval(session_id, tool_call_id, tool_name, arguments)

    def createApproval(
        self,
        session_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> ApprovalRequest:
        """Create a new approval request that needs a user decision (no
        auto-decision applied). In CLI mode prompts via input() synchronously."""
        approval = ApprovalRequest(
            session_id=session_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            arguments=arguments,
        )
        self._store.save(approval)

        if self._interactive:
            # CLI: synchronous approval. Show a readable summary of what the
            # model wants to do; on reject, collect a reason (README §8.5) so
            # the model can be guided instead of seeing a bare "rejected".
            try:
                user_input = input(self._approvalPrompt(tool_name, arguments)).strip().lower()
                if user_input in ("y", "yes"):
                    approval.status = "approved"
                    approval.resolvedBy = "user"
                else:
                    approval.status = "rejected"
                    approval.resolvedBy = "user"
                    try:
                        reason = input("Reason (optional, shown to claw): ").strip()
                    except (EOFError, KeyboardInterrupt):
                        reason = ""
                    approval.reason = reason or "rejected by user"
            except (EOFError, KeyboardInterrupt):
                approval.status = "rejected"
                approval.resolvedBy = "user"
                approval.reason = "no input"
        # Gateway mode: stays pending, returns to caller

        self._store.save(approval)
        return approval

    def _approvalPrompt(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """Build a human-readable CLI approval prompt for this tool call."""
        if tool_name == "select_skill":
            skill = arguments.get("skill_name", "?")
            why = arguments.get("reason", "")
            return f"Approve skill '{skill}'" + (f" ({why})" if why else "") + "? [y/N] "
        if tool_name == "run_command":
            return f"Approve shell command: {arguments.get('command', '?')}  [y/N] "
        if tool_name == "new_shell":
            return f"Approve starting a new shell (cwd={arguments.get('cwd', 'workspace')})? [y/N] "
        if tool_name in ("create_file", "overwrite_file"):
            return f"Approve {tool_name} -> {arguments.get('path', '?')}  [y/N] "
        if tool_name == "edit_file":
            return f"Approve edit_file -> {arguments.get('path', '?')}  [y/N] "
        if tool_name == "copy_attachment_to_workspace":
            return f"Approve copy attachment -> {arguments.get('target_path', '?')}  [y/N] "
        return f"Approve {tool_name}? [y/N] "

    def approve(self, approval_id: str) -> ApprovalRequest | None:
        approval = self._store.load(approval_id)
        if approval is None:
            return None
        approval.status = "approved"
        approval.resolvedBy = "user"
        self._store.save(approval)
        return approval

    def reject(self, approval_id: str, reason: str = "") -> ApprovalRequest | None:
        approval = self._store.load(approval_id)
        if approval is None:
            return None
        approval.status = "rejected"
        approval.reason = reason
        approval.resolvedBy = "user"
        self._store.save(approval)
        return approval

    def waitForDecision(
        self, approval_id: str, poll_interval: float = 0.3,
        cancel_event: Any = None,
    ) -> ApprovalRequest | None:
        """Block until an approval leaves 'pending' (approved/rejected/expired).

        Used in Gateway (web) mode: the agent loop blocks here while the user
        decides via /approvals/{id}/approve|reject. expireDue is polled so the
        timeout (default 300s) eventually expires an unanswered request.

        Returns the (now-decided) approval, the original pending approval if
        the abort event was signalled, or None if it vanished.
        """
        while True:
            if cancel_event is not None and cancel_event.is_set():
                # Abort signalled: return as-is so the caller can record an
                # aborted tool_result instead of an orphan.
                return self._store.load(approval_id)
            self.expireDue()
            approval = self._store.load(approval_id)
            if approval is None or approval.status != "pending":
                return approval
            # Cooperative wait: Event.wait is interruptible (no busy spin).
            if cancel_event is not None:
                cancel_event.wait(timeout=poll_interval)
            else:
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
