import asyncio

from fastapi import APIRouter, HTTPException, UploadFile, File, Query
from fastapi.responses import FileResponse

from agent.attachments.Attachment import SOURCE_WEB_UPLOAD, SOURCES
from gateway.AttachmentStore import AttachmentStore, AttachmentIndex, AttachmentStoreError
from gateway.GatewaySchemas import AttachmentResponse
from gateway.OwnerId import resolveOwnerId


def _toResponse(att, owner_id: str, owner_kind: str) -> AttachmentResponse:
    d = att.toDict()
    return AttachmentResponse(
        attachment_id=d["attachment_id"],
        filename=d["filename"],
        mime_type=d["mime_type"],
        size=d["size"],
        created_at=d["created_at"],
        session_id=owner_id if owner_kind == "session" else None,
        chat_id=owner_id if owner_kind == "chat" else None,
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
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
        file: UploadFile = File(...),
        source: str = Query(SOURCE_WEB_UPLOAD, description="How the file entered: web_upload/paste/drag_drop"),
    ) -> AttachmentResponse:
        owner_id, owner_kind = resolveOwnerId(session_id, chat_id)
        if not file.filename:
            raise HTTPException(status_code=400, detail="Filename required")
        if source not in SOURCES:
            raise HTTPException(status_code=400, detail=f"Invalid source: {source}")
        content = await file.read()
        # Unified funnel: web/paste/drag all become an Attachment via createAttachment.
        try:
            # Writing bytes plus a locked index read-modify-write is real disk
            # work; the backend has one event loop shared by every stream.
            att = await asyncio.to_thread(
                attachment_index.createAttachment,
                session_id=owner_id,
                content=content,
                filename=file.filename,
                mime_type=file.content_type or "application/octet-stream",
                source=source,
                original_path=None,
            )
        except AttachmentStoreError as e:
            raise HTTPException(status_code=507, detail=str(e))
        return _toResponse(att, owner_id, owner_kind)

    @router.get("", response_model=list[AttachmentResponse])
    async def listAttachments(
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
    ) -> list[AttachmentResponse]:
        owner_id, owner_kind = resolveOwnerId(session_id, chat_id)
        attachments = await asyncio.to_thread(attachment_index.list, owner_id)
        return [_toResponse(attachment, owner_id, owner_kind) for attachment in attachments]

    @router.get("/{attachment_id}")
    async def getAttachment(
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
        attachment_id: str = "",
        inline: bool = Query(False, description="Render supported files in the browser instead of downloading."),
    ) -> FileResponse:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        att = await asyncio.to_thread(attachment_index.get, owner_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail="Attachment not found")
        path = await asyncio.to_thread(attachment_store.getPath, owner_id, attachment_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Attachment file not found")
        return FileResponse(
            path,
            media_type="application/pdf" if inline and att.filename.lower().endswith(".pdf") else att.mime_type,
            filename=att.filename,
            content_disposition_type="inline" if inline else "attachment",
        )

    @router.delete("/{attachment_id}")
    async def deleteAttachment(
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
        attachment_id: str = "",
    ) -> dict[str, bool]:
        owner_id, _ = resolveOwnerId(session_id, chat_id)
        att = await asyncio.to_thread(attachment_index.get, owner_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail="Attachment not found")
        try:
            await asyncio.to_thread(attachment_index.delete, owner_id, attachment_id)
        except AttachmentStoreError as e:
            raise HTTPException(status_code=500, detail=str(e))
        return {"ok": True}

    return router
