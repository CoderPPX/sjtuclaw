from pathlib import Path

from agent.workspace.workspace import Workspace
from agent.workspace.path_resolver import PathResolver


WORKSPACES_ROOT = Path("data/workspace")


class WorkspaceManager:
    """Manages workspace lifecycle: create, get, validate, delete.

    Each session can have at most one workspace.
    """

    def __init__(self) -> None:
        WORKSPACES_ROOT.mkdir(parents=True, exist_ok=True)
        self._workspaces: dict[str, Workspace] = {}

    def setWorkspace(self, session_id: str) -> Workspace:
        """Create a new workspace for a session (replaces any existing)."""
        root = WORKSPACES_ROOT / session_id
        root.mkdir(parents=True, exist_ok=True)
        ws = Workspace(root_path=root)
        self._workspaces[session_id] = ws
        return ws

    def getWorkspace(self, session_id: str) -> Workspace | None:
        """Get the workspace for a session."""
        return self._workspaces.get(session_id)

    def getResolver(self, session_id: str) -> PathResolver | None:
        """Get a PathResolver for a session's workspace."""
        ws = self._workspaces.get(session_id)
        if ws is None:
            return None
        return PathResolver(ws.root_path)

    def deleteWorkspace(self, session_id: str) -> None:
        """Delete a workspace (files remain on disk)."""
        self._workspaces.pop(session_id, None)
