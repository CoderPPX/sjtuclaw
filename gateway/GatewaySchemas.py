from pydantic import BaseModel, Field
from typing import Optional


class ChatRequest(BaseModel):
    session_id: str
    message: str
    stream: bool = False


class ChatResponse(BaseModel):
    assistant_message: str = ""
    session_id: str = ""
    error: Optional[str] = None


class SessionCreateRequest(BaseModel):
    title: str = "Default"


class SessionUpdateRequest(BaseModel):
    title: str


class SessionResponse(BaseModel):
    session_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0
    compacted_up_to: int = 0


class AttachmentResponse(BaseModel):
    attachment_id: str
    filename: str
    mime_type: str
    size: int
    created_at: str
    session_id: str


class ErrorResponse(BaseModel):
    error: str
    detail: str = ""
