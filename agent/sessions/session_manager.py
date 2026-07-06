from agent.sessions.session import Session
from agent.sessions.session_store import SessionStore, SessionStoreError


class SessionManager:
    """Manages creation, switching, and lifecycle of sessions.

    This is the primary entry point for session operations.
    """

    def __init__(self) -> None:
        self._store = SessionStore()
        self._sessions: dict[str, Session] = {}
        self._current_session_id: str | None = None
        self._loadExistingSessions()

    def _loadExistingSessions(self) -> None:
        """Load all sessions from disk into memory on startup."""
        sids = self._store.list()
        for sid in sids:
            try:
                session = self._store.load(sid)
                self._sessions[sid] = session
            except SessionStoreError:
                pass
        if self._sessions:
            self._current_session_id = next(iter(self._sessions))
        else:
            self.new()

    def new(self) -> Session:
        """Create a new session and set it as current."""
        session = Session()
        self._sessions[session.session_id] = session
        self._current_session_id = session.session_id
        return session

    def switch(self, session_id: str) -> Session | None:
        """Switch to an existing session by ID.

        Returns the session if found, None otherwise.
        """
        if session_id not in self._sessions:
            # Try loading from disk
            try:
                session = self._store.load(session_id)
                self._sessions[session_id] = session
            except SessionStoreError:
                return None
        self._current_session_id = session_id
        self._sessions[session_id].touch()
        return self._sessions[session_id]

    def list(self) -> list[Session]:
        """Return all sessions sorted by creation time."""
        return sorted(
            self._sessions.values(),
            key=lambda s: s.created_at,
        )

    def rename(self, session_id: str, title: str) -> bool:
        """Rename a session. Returns True on success."""
        session = self._sessions.get(session_id)
        if session is None:
            return False
        session.title = title
        session.touch()
        return True

    def delete(self, session_id: str) -> bool:
        """Delete a session. Returns True on success."""
        if session_id not in self._sessions:
            return False
        del self._sessions[session_id]
        self._store.delete(session_id)
        if self._current_session_id == session_id:
            if self._sessions:
                # Switch to first available
                self._current_session_id = next(iter(self._sessions))
            else:
                self.new()
        return True

    def current(self) -> Session | None:
        """Return the current active session."""
        if self._current_session_id is None:
            return None
        return self._sessions.get(self._current_session_id)

    def saveAll(self) -> None:
        """Persist all sessions to disk."""
        for session in self._sessions.values():
            try:
                self._store.save(session)
            except SessionStoreError:
                pass
