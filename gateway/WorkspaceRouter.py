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
    so the user types an absolute path; this endpoint validates that the path
    exists and is a directory before a session is created.
    """
    router = APIRouter(prefix="/workspace", tags=["workspace"])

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
