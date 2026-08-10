from copy import copy
import sys
from pathlib import Path

from agent.sessions.Session import Session
from agent.sessions.SessionStore import SessionStore, SessionStoreError


class SessionManager:
    """Manages creation, switching, and lifecycle of sessions."""

    def __init__(self, store: SessionStore | None = None, model_selection_factory=None) -> None:
        self._store = store or SessionStore()
        self._sessions: dict[str, Session] = {}
        self._current_session_id: str | None = None
        # Session-scoped stores whose data must be cascaded on delete.
        self._cleaners: list = []
        self._model_selection_factory = model_selection_factory
        self._loadExistingSessions()

    def registerSessionCleaner(self, cleaner) -> None:
        """Register a store with a deleteForSession(session_id) method, called
        on session deletion to cascade-remove its data (attachments, shells,
        approvals, skill-usage, scheduler tasks)."""
        self._cleaners.append(cleaner)

    def _loadExistingSessions(self) -> None:
        """Load all sessions from disk into memory on startup."""
        sids = self._store.list()
        for sid in sids:
            try:
                session = self._store.load(sid)
            except SessionStoreError as e:
                print(f"Warning: Failed to load session {sid[:8]}...: {e}", file=sys.stderr)
                continue
            # Invariant: every session must have a bound workspace. Legacy
            # sessions persisted before workspace-binding are skipped.
            if not session.workspacePath:
                print(f"Warning: Skipping session {sid[:8]}... (no bound workspace)", file=sys.stderr)
                continue
            self._sessions[sid] = session
        if self._sessions:
            self._current_session_id = next(iter(self._sessions))
        else:
            self._current_session_id = None  # allow zero sessions; no auto-Default

    def new(self, workspace_path: str, title: str = "New Session", model_selection=None) -> Session:
        """Create a new session bound to an immutable workspace, persist it,
        and set it as current.

        The workspace path must point to an existing directory — a session
        can never exist without a bound workspace.
        """
        if not workspace_path or not str(workspace_path).strip():
            raise ValueError("A workspace path is required to create a session")
        root = Path(workspace_path).expanduser()
        if not root.is_dir():
            raise ValueError(f"Workspace does not exist or is not a directory: {workspace_path}")
        selection = model_selection
        if selection is None and self._model_selection_factory is not None:
            selection = self._model_selection_factory()
        session = Session(
            title=title, workspace_path=str(root), model_selection=selection
        )
        self._sessions[session.sessionId] = session
        self._current_session_id = session.sessionId
        self._store.save(session)  # SessionStoreError propagates (no silent drop)
        return session

    def updateModelSelection(self, session_id: str, selection) -> bool:
        return self.updateMetadata(session_id, model_selection=selection) is not None

    def updateMetadata(self, session_id: str, title=None, model_selection=None) -> Session | None:
        """Persist metadata before publishing the updated in-memory object."""
        session = self.loadOrGet(session_id)
        if session is None:
            return None
        candidate = copy(session)
        if title is not None:
            candidate.title = title
        if model_selection is not None:
            candidate.modelSelection = model_selection
        self._store.save(candidate)
        # Preserve object identity for runtime/scheduler holders.
        session.__dict__.update(candidate.__dict__)
        return session

    def switch(self, session_id: str) -> Session | None:
        """Switch to an existing session by ID."""
        if session_id not in self._sessions:
            try:
                session = self._store.load(session_id)
                self._sessions[session_id] = session
            except SessionStoreError:
                return None
        self._current_session_id = session_id
        self._sessions[session_id].touch()
        return self._sessions[session_id]

    def loadOrGet(self, session_id: str) -> Session | None:
        """Return a session by id WITHOUT changing the current session.

        Read-only access for operations (e.g. /compact, scheduler triggers)
        that must not hijack the global current-session pointer. Loads from
        the store if not in memory.
        """
        if session_id not in self._sessions:
            try:
                self._sessions[session_id] = self._store.load(session_id)
            except SessionStoreError:
                return None
        return self._sessions[session_id]

    def list(self) -> list[Session]:
        """Return all sessions sorted by creation time."""
        return sorted(self._sessions.values(), key=lambda s: s.createdAt)

    def rename(self, session_id: str, title: str) -> bool:
        """Rename a session and persist to disk. Returns True on success."""
        session = self._sessions.get(session_id)
        if session is None:
            return False
        # Check for duplicate names (no auto-numbering)
        for s in self._sessions.values():
            if s.sessionId != session_id and s.title == title:
                return False  # duplicate name — caller should report it
        session.title = title
        session.touch()
        self._store.save(session)  # SessionStoreError propagates (no silent drop)
        return True

    def renameSession(self, session_id: str, new_name: str) -> bool:
        """Alias for rename() matching the public API naming convention."""
        return self.rename(session_id, new_name)

    def delete(self, session_id: str) -> bool:
        """Delete a session. Returns True on success."""
        if session_id not in self._sessions:
            return False
        del self._sessions[session_id]
        self._store.delete(session_id)
        # Cascade: remove this session's data from every session-scoped store
        # (attachments, shells, approvals, skill-usage, scheduler tasks).
        for cleaner in self._cleaners:
            try:
                cleaner.deleteForSession(session_id)
            except Exception as e:  # noqa: BLE001 - best-effort cleanup
                print(f"Warning: session cleanup failed for {session_id[:8]}...: {e}", file=sys.stderr)
        if self._current_session_id == session_id:
            if self._sessions:
                self._current_session_id = next(iter(self._sessions))
            else:
                self._current_session_id = None  # no auto-Default on delete
        return True

    def current(self) -> Session | None:
        """Return the current active session."""
        if self._current_session_id is None:
            return None
        return self._sessions.get(self._current_session_id)

    def save(self, session_id: str) -> bool:
        """Persist a single session to disk so its history survives a restart.

        Returns True if the session was found and saved, False otherwise.
        """
        session = self._sessions.get(session_id)
        if session is None:
            return False
        try:
            self._store.save(session)
            return True
        except SessionStoreError:
            return False

    def saveAll(self) -> None:
        """Persist all sessions to disk."""
        failed: list[str] = []
        for session in self._sessions.values():
            try:
                self._store.save(session)
            except SessionStoreError as e:
                failed.append(f"{session.sessionId[:8]}...: {e}")
        if failed:
            print(f"Warning: Failed to save {len(failed)} session(s)", file=sys.stderr)
