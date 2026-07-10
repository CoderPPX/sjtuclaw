from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import BaseModel


class WorkspaceValidateResponse(BaseModel):
    path: str
    resolved: str
    exists: bool
    is_dir: bool
    valid: bool


def createWorkspaceRouter() -> APIRouter:
    """Workspace routes for the session-creation flow.

    The WebUI cannot read real filesystem paths from a browser folder picker,
    so the user types an absolute path; these endpoints help the user find the
    right directory: ``/workspace/list`` provides directory-name completion
    (like a basic ``ls`` with prefix filtering) and ``/workspace/validate``
    confirms the path is a real directory before the session is created.

    Both endpoints are served by the Gateway (server-side FS access only) so
    the frontend never touches the filesystem directly (README §6.5, §8.6).
    """
    router = APIRouter(prefix="/workspace", tags=["workspace"])

    @router.get("/list")
    async def listWorkspaceEntries(
        prefix: str = Query("", description="Partial path to complete — returns matching subdirectory names"),
    ) -> list[dict]:
        """List directory entries matching a typed path prefix (directories only).

        Used by the WebUI's WorkspaceDialog for auto-completion as the user
        types an absolute or ``~``-prefixed path. Returns only directories
        (workspace selection requires an existing directory; files are excluded).
        """
        raw = prefix.strip()
        if not raw:
            return []

        # Bare tilde or tilde-slash → list the home directory itself.
        if raw in ("~", "~/", "~\\"):
            parent = Path("~").expanduser()
            partial = ""
        else:
            p = Path(raw).expanduser()
            if raw[-1] in ("/", "\\"):
                parent = p
                partial = ""
            else:
                parent = p.parent
                partial = p.name

        if not parent.is_dir():
            return []

        from gateway.LocalFilesystemAccessor import LocalDirectoryLister

        lister = LocalDirectoryLister()
        try:
            entries = lister.listEntries(str(parent))
        except (OSError, ValueError):
            return []

        result: list[dict] = []
        for name, is_dir in entries:
            if not is_dir:
                continue
            if name.lower().startswith(partial.lower()):
                full = (parent / name).resolve()
                result.append({"name": name + "/", "path": str(full)})

        result.sort(key=lambda x: x["name"].lower())
        return result

    @router.get("/validate", response_model=WorkspaceValidateResponse)
    async def validateWorkspace(
        path: str = Query("", description="Absolute path to validate"),
    ) -> WorkspaceValidateResponse:
        raw = path.strip()
        if not raw:
            return WorkspaceValidateResponse(
                path="", resolved="", exists=False, is_dir=False, valid=False,
            )
        p = Path(raw).expanduser()
        exists = p.exists()
        is_dir = p.is_dir() if exists else False
        resolved = str(p.resolve()) if exists else ""
        return WorkspaceValidateResponse(
            path=raw, resolved=resolved, exists=exists, is_dir=is_dir, valid=is_dir,
        )

    return router
