
from agent.UserMessages import LocalizedText
import asyncio
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Query
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError

from agent.attachments.Attachment import Attachment, SOURCE_WEB_UPLOAD, SOURCES
from gateway.AttachmentStore import AttachmentStore, AttachmentIndex, AttachmentStoreError, validateStorageId
from gateway.GatewaySchemas import AttachmentResponse
from gateway.OwnerId import resolveOwnerId
from agent.conversations.ConversationRepository import ConversationRepository

#: One attachment may not exceed this. The declared Content-Length rejects
#: honest oversize uploads early; the streamed read enforces the same cap
#: regardless of what the client declared, before anything is written under
#: data/.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

#: Chunk size for the capped upload read; memory stays bounded at cap + chunk
#: even when a client lies about (or omits) Content-Length.
UPLOAD_CHUNK_BYTES = 1024 * 1024


def _inlineMime(path: Path) -> str | None:
    """Only verified raster images and PDF signatures may render inline."""
    with path.open("rb") as handle:
        if handle.read(5) == b"%PDF-":
            return "application/pdf"
    try:
        with Image.open(path) as image:
            mime = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}.get(image.format)
            if mime is not None:
                image.verify()
                return mime
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        pass
    return None


async def _storageCall(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return await asyncio.to_thread(function, *args, **kwargs)
    except AttachmentStoreError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


async def _readCappedUpload(file: UploadFile) -> bytes:
    """Read the upload in chunks, buffering at most MAX_UPLOAD_BYTES.

    The Content-Length check only stops honest clients; this bounds the
    buffered bytes even when the body arrives chunked or the header lied.
    """
    chunks: list[bytes] = []
    received = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            return b"".join(chunks)
        received += len(chunk)
        if received > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=LocalizedText('errors.uploadTooLarge', "This file is too large to attach."))
        chunks.append(chunk)


def _toResponse(att: Attachment, owner_id: str, owner_kind: str) -> AttachmentResponse:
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
    repository: ConversationRepository,
    runner: Any = None,
) -> APIRouter:
    router = APIRouter(prefix="/attachments", tags=["attachments"])

    async def requireOwner(
        request: Request,
        session_id: str | None = Query(None),
        chat_id: str | None = Query(None),
    ) -> tuple[str, str]:
        owner_id, owner_kind = resolveOwnerId(session_id, chat_id)
        try:
            validateStorageId(owner_id)
            if "attachment_id" in request.path_params:
                validateStorageId(request.path_params["attachment_id"])
        except AttachmentStoreError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if await repository.get(owner_kind, owner_id) is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.conversationNotFound', "Conversation not found"))
        return owner_id, owner_kind

    @router.post("", response_model=AttachmentResponse)
    async def uploadAttachment(
        request: Request,
        owner: tuple[str, str] = Depends(requireOwner),
        file: UploadFile = File(...),
        source: str = Query(SOURCE_WEB_UPLOAD, description="How the file entered: web_upload/paste/drag_drop"),
    ) -> AttachmentResponse:
        owner_id, owner_kind = owner
        if not file.filename:
            raise HTTPException(status_code=400, detail=LocalizedText('errors.filenameRequired', "Filename required"))
        if source not in SOURCES:
            raise HTTPException(status_code=400, detail=LocalizedText('errors.invalidAttachment', f"Invalid source: {source}"))
        declared = request.headers.get("content-length")
        try:
            tooLarge = declared is not None and int(declared) > MAX_UPLOAD_BYTES
        except ValueError:
            tooLarge = True
        if tooLarge:
            raise HTTPException(status_code=413, detail=LocalizedText('errors.uploadTooLarge', "This file is too large to attach."))
        content = await _readCappedUpload(file)
        # Unified funnel: web/paste/drag all become an Attachment via createAttachment.
        # Disk work stays off the backend's shared event loop.
        att = await _storageCall(
            attachment_index.createAttachment,
            session_id=owner_id,
            content=content,
            filename=file.filename,
            mime_type=file.content_type or "application/octet-stream",
            source=source,
            original_path=None,
        )
        return _toResponse(att, owner_id, owner_kind)

    @router.get("", response_model=list[AttachmentResponse])
    async def listAttachments(
        owner: tuple[str, str] = Depends(requireOwner),
    ) -> list[AttachmentResponse]:
        owner_id, owner_kind = owner
        attachments = await _storageCall(attachment_index.list, owner_id)
        return [_toResponse(attachment, owner_id, owner_kind) for attachment in attachments]

    @router.get("/{attachment_id}")
    async def getAttachment(
        owner: tuple[str, str] = Depends(requireOwner),
        attachment_id: str = "",
        inline: bool = Query(False, description="Render supported files in the browser instead of downloading."),
    ) -> FileResponse:
        owner_id, _ = owner
        att = await _storageCall(attachment_index.get, owner_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.attachmentNotFound', "Attachment not found"))
        path = await _storageCall(attachment_store.getPath, owner_id, attachment_id)
        if path is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.fileNotFound', "Attachment file not found"))
        mime = await asyncio.to_thread(_inlineMime, path) if inline else None
        return FileResponse(
            path,
            media_type=mime or "application/octet-stream",
            filename=att.filename,
            content_disposition_type="inline" if mime else "attachment",
            headers={"X-Content-Type-Options": "nosniff",
                     "Content-Security-Policy": "sandbox; default-src 'none'"} if mime is None else {"X-Content-Type-Options": "nosniff"},
        )

    @router.delete("/{attachment_id}")
    async def deleteAttachment(
        owner: tuple[str, str] = Depends(requireOwner),
        attachment_id: str = "",
    ) -> dict[str, bool]:
        owner_id, owner_kind = owner
        att = await _storageCall(attachment_index.get, owner_id, attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail=LocalizedText('errors.attachmentNotFound', "Attachment not found"))
        # A run loads attachment bytes after listing them; deleting mid-turn
        # would abort the whole run with "content missing".
        if runner is not None and runner.isBusy(owner_kind, owner_id):
            raise HTTPException(status_code=409, detail=LocalizedText('errors.attachmentBusy', "Cannot remove an attachment while a run is active"))
        await _storageCall(attachment_index.delete, owner_id, attachment_id)
        return {"ok": True}

    return router
