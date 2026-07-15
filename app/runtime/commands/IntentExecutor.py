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

    def __init__(self, session_manager, approval_manager=None) -> None:
        self._sm = session_manager
        self._am = approval_manager

    def canFulfill(self, intent_kind: str) -> bool:
        return intent_kind in self._FULFILLABLE

    def _resolveSession(self, selector: str):
        """Resolve a session selector (id or title) to a Session, or None.

        Tries exact id match first, then exact title match. If multiple
        sessions share the title, returns the most recently updated one.
        """
        try:
            sessions = self._sm.list()
        except Exception:
            return None
        for s in sessions:
            if s.session_id == selector:
                return s
        matches = [s for s in sessions if s.title == selector]
        if matches:
            return sorted(matches, key=lambda s: s.updated_at, reverse=True)[0]
        return None

    def fulfill(self, intent: CommandIntent) -> CommandOutcome:
        k = intent.kind
        if k == "list_sessions":
            # The frontend refreshes its list from /sessions; no payload needed.
            return CommandOutcome(kind="result", result={
                "intent_kind": k, "title": "Sessions", "lines": ["Session list refreshed."],
            })
        if k == "switch_session":
            session = self._resolveSession(intent.selector)
            if session is None:
                return CommandOutcome(
                    kind="error",
                    message=f"No session matching '{intent.selector}'. "
                    f"Use /session list to see names.",
                )
            return CommandOutcome(kind="result", result={
                "intent_kind": k, "session_id": session.session_id,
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
            if not self._sm.delete(intent.session_id):
                return CommandOutcome(kind="error", message=f"Session not found: {intent.session_id}")
            return CommandOutcome(kind="result", result={
                "intent_kind": k, "session_id": intent.session_id,
                "title": "Deleted session", "lines": [intent.session_id],
            })
        if k == "set_permission_mode":
            mode = str(getattr(intent, "mode", "ask"))
            if self._am is None:
                return CommandOutcome(kind="error", message="Approval manager not available.")
            try:
                self._am.setPermissionMode(mode)
            except ValueError as e:
                return CommandOutcome(kind="error", message=str(e))
            return CommandOutcome(kind="result", result={
                "intent_kind": k,
                "title": f"Permission mode: {mode}",
                "lines": [f"Mode set to '{mode}'. All approval decisions follow this mode."],
            })
        return CommandOutcome(kind="error", message=f"IntentExecutor cannot fulfill: {k}")
