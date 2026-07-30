"""IntentExecutor - fulfills stateless command Intents server-side.

The Slash Command Framework's stated purpose is one Runtime-owned command path
shared by every frontend (web, future CLI/bot). Without this executor, each
frontend must reimplement the Intent -> action mapping (which SessionManager
call each intent maps to). IntentExecutor fulfills the stateless intents
against the services the Runtime already owns, so a frontend only renders the
result + syncs local state.

Stateless intents fulfilled here: /session list|switch|rename|delete.
UI-specific intents stay as Intents for the frontend:
  - create_session (without --workspace) -> opens a dialog
  - skill_run -> streams via /chat/stream
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandIntent, CommandOutcome


class IntentExecutor:
    """Fulfills stateless command Intents against Runtime services."""

    _FULFILLABLE = {"list_sessions", "switch_session", "rename_session", "delete_session",
                     "set_permission_mode"}

    def __init__(self, session_manager, chat_manager=None, approval_manager=None) -> None:
        self._sm = session_manager
        self._cm = chat_manager
        self._am = approval_manager

    def canFulfill(self, intent_kind: str) -> bool:
        return intent_kind in self._FULFILLABLE

    def _resolveSession(self, selector: str, *, by_id: bool):
        """Resolve strictly by title, unless the command explicitly used --id.

        Returns ``(session, error_message)``. Duplicate titles are treated as
        ambiguous rather than silently picking one; the user can disambiguate
        with the id shown by ``/session list``.
        """
        try:
            sessions = self._sm.list()
        except Exception:
            return None, "Session list is unavailable."
        if by_id:
            for session in sessions:
                if session.session_id == selector:
                    return session, None
            return None, f"No session with id '{selector}'."

        matches = [s for s in sessions if s.title == selector]
        if len(matches) == 1:
            return matches[0], None
        if len(matches) > 1:
            return (
                None,
                f"Multiple sessions are named '{selector}'. "
                "Use /session list, then retry with --id.",
            )
        return None, f"No session named '{selector}'."

    @staticmethod
    def _sessionLine(session, current_id: str | None) -> str:
        marker = "* " if session.session_id == current_id else "  "
        return (
            f"{marker}{session.title} | id={session.session_id} | "
            f"workspace={session.workspace_path}"
        )

    def fulfill(
        self,
        intent: CommandIntent,
        owner_id: str | None = None,
        owner_type: str = "session",
    ) -> CommandOutcome:
        k = intent.kind
        if k == "list_sessions":
            sessions = self._sm.list()
            current_id = getattr(intent, "current_session_id", None)
            lines = [self._sessionLine(s, current_id) for s in sessions]
            if not lines:
                lines = ["No sessions."]
            return CommandOutcome(kind="result", result={
                "intent_kind": k,
                "title": f"Sessions ({len(sessions)})",
                "lines": lines,
            })
        if k == "switch_session":
            session, error = self._resolveSession(
                intent.selector,
                by_id=bool(getattr(intent, "by_id", False)),
            )
            if session is None:
                return CommandOutcome(
                    kind="error",
                    message=error or f"No session matching '{intent.selector}'.",
                )
            return CommandOutcome(kind="result", result={
                "intent_kind": k, "session_id": session.session_id,
                "approval_mode": session.approval_mode,
                "title": "Switched session", "lines": [session.title, session.session_id],
            })
        if k == "rename_session":
            if not self._sm.rename(intent.session_id, intent.title):
                return CommandOutcome(kind="error", message=f"Session not found or title taken: {intent.session_id}")
            return CommandOutcome(kind="result", result={
                "intent_kind": k, "session_id": intent.session_id,
                "title": "Renamed session", "lines": [intent.session_id, "-> " + intent.title],
            })
        if k == "delete_session":
            session, error = self._resolveSession(
                intent.selector,
                by_id=bool(getattr(intent, "by_id", False)),
            )
            if session is None:
                return CommandOutcome(
                    kind="error",
                    message=error or f"No session matching '{intent.selector}'.",
                )
            session_id = session.session_id
            title = session.title
            if not self._sm.delete(session_id):
                return CommandOutcome(kind="error", message=f"Session not found: {session_id}")
            return CommandOutcome(kind="result", result={
                "intent_kind": k,
                "session_id": session_id,
                "title": "Deleted session",
                "lines": [title, session_id],
            })
        if k == "set_permission_mode":
            mode = str(getattr(intent, "mode", "ask"))
            if self._am is None:
                return CommandOutcome(kind="error", message="Approval manager not available.")
            try:
                self._am.setPermissionMode(mode)
            except ValueError as e:
                return CommandOutcome(kind="error", message=str(e))
            # Persist the mode with the active session/chat so it survives
            # restart (per-context approval mode). Best-effort: if no context
            # is active the in-memory mode above still applies for this process.
            self._persistApprovalMode(owner_id, owner_type, mode)
            return CommandOutcome(kind="result", result={
                "intent_kind": k,
                "title": f"Permission mode: {mode}",
                "lines": [f"Mode set to '{mode}'. All approval decisions follow this mode."],
            })
        return CommandOutcome(kind="error", message=f"IntentExecutor cannot fulfill: {k}")

    def _persistApprovalMode(self, owner_id: str | None, owner_type: str, mode: str) -> None:
        """Persist the approval mode to the active session/chat (per-context)."""
        if not owner_id:
            return
        try:
            if owner_type == "chat" and self._cm is not None:
                chat = self._cm.loadOrGet(owner_id)
                if chat is not None:
                    chat.approval_mode = mode
                    self._cm.save(owner_id)
            elif self._sm is not None:
                session = self._sm.loadOrGet(owner_id)
                if session is not None:
                    session.approval_mode = mode
                    self._sm.save(owner_id)
        except Exception:
            pass  # best-effort; in-memory mode already applied
