"""Gateway download router - serves files registered by DownloadTool.

The download_id is opaque; only files the runtime explicitly registered (which
are workspace files) can be fetched. The Gateway never reads arbitrary paths.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from gateway.DownloadRegistry import DownloadRegistry


def createDownloadRouter(registry: DownloadRegistry) -> APIRouter:
    router = APIRouter(prefix="/downloads", tags=["downloads"])

    @router.get("")
    async def listDownloads() -> list[dict]:
        return registry.list()

    @router.get("/{download_id}")
    async def download(download_id: str) -> FileResponse:
        path = registry.get(download_id)
        if path is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.fileNotFound', "Download not found"))
        if not path.exists():
            raise HTTPException(status_code=404, detail=LocalizedText('errors.fileNotFound', "File not found on disk"))
        return FileResponse(str(path), filename=path.name)

    return router
