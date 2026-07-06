from fastapi import APIRouter, HTTPException, UploadFile, File, Query

from gateway.attachment_store import AttachmentStore, AttachmentIndex
from gateway.schemas import AttachmentResponse


def createAttachmentRouter(
    attachment_store: AttachmentStore,
    attachment_index: AttachmentIndex,
) -> APIRouter:
    router = APIRouter(prefix="/attachments", tags=["attachments"])

    @router.post("", response_model=AttachmentResponse)
    async def upload_attachment(
        session_id: str = Query(...),
        file: UploadFile = File(...),
    ):
        if not file.filename:
            raise HTTPException(status_code=400, detail="Filename required")

        content = await file.read()
        attachment_id = attachment_store.save(session_id, file.filename, content)

        mime_type = file.content_type or "application/octet-stream"
        meta = attachment_index.add(
            session_id=session_id,
            attachment_id=attachment_id,
            filename=file.filename,
            mime_type=mime_type,
            size=len(content),
        )

        return AttachmentResponse(
            attachment_id=attachment_id,
            filename=meta["filename"],
            mime_type=meta["mime_type"],
            size=meta["size"],
            created_at=meta["created_at"],
            session_id=session_id,
        )

    @router.get("", response_model=list[AttachmentResponse])
    async def list_attachments(session_id: str = Query(...)):
        return [
            AttachmentResponse(
                attachment_id=m["attachment_id"],
                filename=m["filename"],
                mime_type=m["mime_type"],
                size=m["size"],
                created_at=m["created_at"],
                session_id=session_id,
            )
            for m in attachment_index.list(session_id)
        ]

    @router.get("/{attachment_id}")
    async def get_attachment(session_id: str = Query(...), attachment_id: str = ""):
        meta = attachment_index.get(session_id, attachment_id)
        if meta is None:
            raise HTTPException(status_code=404, detail="Attachment not found")

        path = attachment_store.getPath(session_id, attachment_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Attachment file not found")

        from fastapi.responses import FileResponse
        return FileResponse(path, media_type=meta["mime_type"], filename=meta["filename"])

    @router.delete("/{attachment_id}")
    async def delete_attachment(session_id: str = Query(...), attachment_id: str = ""):
        meta = attachment_index.get(session_id, attachment_id)
        if meta is None:
            raise HTTPException(status_code=404, detail="Attachment not found")

        attachment_store.delete(session_id, attachment_id)
        attachment_index.delete(session_id, attachment_id)
        return {"ok": True}

    return router
