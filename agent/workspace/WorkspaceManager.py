from pathlib import Path

from agent.workspace.Workspace import Workspace
from agent.workspace.PathResolver import PathResolver


class WorkspaceManagerError(Exception):
    """Raised when workspace binding fails (e.g. invalid or missing path)."""
    pass


class WorkspaceManager:
    """Binds a real, user-selected directory as a session's immutable workspace.

    Each session is bound to exactly one workspace at creation time. The
    binding is immutable for the lifetime of the session. Bindings live in
    memory; the bound path is persisted on the Session itself, so after a
    restart PydanticConversationRunner calls ensureBound() to re-establish the binding
    lazily from the session's stored path.
    """

    def __init__(self) -> None:
        self._workspaces: dict[str, Workspace] = {}

    def bindWorkspace(self, session_id: str, root_path: str) -> Workspace:
        """Bind a workspace for a session. The path must be an existing directory.

        Called once at session creation. Re-binding an already-bound session
        is refused — workspaces are immutable.
        """
        if session_id in self._workspaces:
            raise WorkspaceManagerError(f"Session {session_id[:8]} already has a workspace")
        root = Path(root_path).expanduser()
        if not root.is_dir():
            raise WorkspaceManagerError(f"Workspace does not exist or is not a directory: {root_path}")
        ws = Workspace(root_path=root)
        self._workspaces[session_id] = ws
        return ws

    def ensureBound(self, session_id: str, root_path: str) -> Workspace | None:
        """Idempotently ensure a session's workspace is bound.

        Used by PydanticConversationRunner at the start of a run to re-establish the
        in-memory binding after a process restart (the path is persisted on
        the Session). An existing binding is never replaced — immutability is
        preserved even if a different path is supplied.
        """
        existing = self._workspaces.get(session_id)
        if existing is not None:
            return existing
        try:
            return self.bindWorkspace(session_id, root_path)
        except WorkspaceManagerError:
            return None

    def getWorkspace(self, session_id: str) -> Workspace | None:
        """Get the workspace bound to a session, or None."""
        return self._workspaces.get(session_id)

    def getResolver(self, session_id: str) -> PathResolver | None:
        """Get a PathResolver for a session's workspace."""
        ws = self._workspaces.get(session_id)
        if ws is None:
            return None
        return PathResolver(ws.rootPath)

    def deleteWorkspace(self, session_id: str) -> None:
        """Drop the in-memory binding for a session (files on disk are untouched)."""
        self._workspaces.pop(session_id, None)
