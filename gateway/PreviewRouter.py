from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from agent.documents.DocumentPreviewService import (
    DocumentPreviewError,
    DocumentPreviewLocatorError,
    DocumentPreviewNotFoundError,
    DocumentPreviewNotReadyError,
    DocumentPreviewService,
    DocumentPreviewUnsupportedError,
)
from gateway.OwnerId import resolveOwnerId


class PreviewPrepareRequest(BaseModel):
    force: bool = False


def _raiseHttp(error: DocumentPreviewError) -> None:
    if isinstance(error, DocumentPreviewNotFoundError):
        raise HTTPException(status_code=404, detail=str(error)) from error
    if isinstance(error, DocumentPreviewNotReadyError):
        raise HTTPException(status_code=409, detail=str(error)) from error
    if isinstance(error, DocumentPreviewUnsupportedError):
        raise HTTPException(status_code=415, detail=str(error)) from error
    if isinstance(error, DocumentPreviewLocatorError):
        raise HTTPException(status_code=422, detail=str(error)) from error
    raise HTTPException(status_code=500, detail=str(error)) from error


def createPreviewRouter(preview_service: DocumentPreviewService) -> APIRouter:
    router = APIRouter(prefix="/attachments", tags=["attachment-preview"])

    @router.get("/{attachment_id}/preview")
    async def getPreview(
        attachment_id: str,
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
    ) -> dict[str, Any]:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        try:
            return preview_service.getManifest(owner_id, attachment_id)
        except DocumentPreviewError as error:
            _raiseHttp(error)

    @router.post("/{attachment_id}/preview/prepare")
    async def preparePreview(
        attachment_id: str,
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
        payload: PreviewPrepareRequest = PreviewPrepareRequest(),
    ) -> dict[str, Any]:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        try:
            return preview_service.prepare(
                owner_id, attachment_id, force=payload.force,
            )
        except DocumentPreviewError as error:
            _raiseHttp(error)

    @router.get("/{attachment_id}/preview/pages/{page}")
    async def getPreviewPage(
        attachment_id: str,
        page: int,
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
    ) -> dict[str, Any]:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        try:
            return preview_service.getPage(owner_id, attachment_id, page)
        except DocumentPreviewError as error:
            _raiseHttp(error)

    @router.get("/{attachment_id}/preview/tables/{table_index}")
    async def getPreviewTable(
        attachment_id: str,
        table_index: int,
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
    ) -> dict[str, Any]:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        try:
            return preview_service.getTable(
                owner_id, attachment_id, table_index,
            )
        except DocumentPreviewError as error:
            _raiseHttp(error)

    return router
