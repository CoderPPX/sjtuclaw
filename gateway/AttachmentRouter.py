from fastapi import APIRouter, HTTPException, UploadFile, File, Query
from fastapi.responses import FileResponse

from agent.attachments.Attachment import SOURCE_WEB_UPLOAD, SOURCES
from gateway.AttachmentStore import AttachmentStore, AttachmentIndex, AttachmentStoreError
from gateway.GatewaySchemas import AttachmentResponse


def _toResponse(att, session_id: str) -> AttachmentResponse:
    d = att.toDict()
    return AttachmentResponse(
        attachment_id=d["attachment_id"],
        filename=d["filename"],
        mime_type=d["mime_type"],
        size=d["size"],
        created_at=d["created_at"],
        session_id=session_id,
        source=d["source"],
        original_path=d["original_path"],
    )


def createAttachmentRouter(
    attachment_store: AttachmentStore,
    attachment_index: AttachmentIndex,
) -> APIRouter:
    router = APIRouter(prefix="/attachments", tags=["attachments"])

    @router.post("", response_model=AttachmentResponse)
    async def uploadAttachment(
        session_id: str = Query(...),
        file: UploadFile = File(...),
        source: str = Query(SOURCE_WEB_UPLOAD, description="How the file entered: web_upload/paste/drag_drop"),
    ) -> AttachmentResponse:
        if not file.filename:
            raise HTTPException(status_code=400, detail="Filename required")
        if source not in SOURCES:
            raise HTTPException(status_code=400, detail=f"Invalid source: {source}")
        content = await file.read()
        # Unified funnel: web/paste/drag all become an Attachment via createAttachment.
        try:
            att = attachment_index.createAttachment(
                session_id=session_id,
                content=content,
                filename=file.filename,
                mime_type=file.content_type or "application/octet-stream",
                source=source,
                original_path=None,
            )
        except AttachmentStoreError as e:
            raise HTTPException(status_code=507, detail=str(e))
        return _toResponse(att, session_id)

    @router.get("", response_model=list[AttachmentResponse])
    async def listAttachments(session_id: str = Query(...)) -> list[AttachmentResponse]:
        return [_toResponse(a, session_id) for a in attachment_index.list(session_id)]

    @router.get("/{attachment_id}")
    async def getAttachment(
        session_id: str = Query(...),
        attachment_id: str = "",
        inline: bool = Query(False, description="Render supported files in the browser instead of downloading."),
    ) -> FileResponse:
        att = attachment_index.get(session_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail="Attachment not found")
        path = attachment_store.getPath(session_id, attachment_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Attachment file not found")
        return FileResponse(
            path,
            media_type=att.mime_type,
            filename=att.filename,
            content_disposition_type="inline" if inline else "attachment",
        )

    @router.delete("/{attachment_id}")
    async def deleteAttachment(session_id: str = Query(...), attachment_id: str = "") -> dict[str, bool]:
        att = attachment_index.get(session_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail="Attachment not found")
        try:
            attachment_index.delete(session_id, attachment_id)
        except AttachmentStoreError as e:
            raise HTTPException(status_code=500, detail=str(e))
        return {"ok": True}

    return router
