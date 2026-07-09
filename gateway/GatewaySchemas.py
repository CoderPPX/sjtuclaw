from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Optional


class ChatRequest(BaseModel):
    session_id: str
    message: str
    stream: bool = False
    # Optional explicit skill (README §9.3 mode 1) for /skill <name> <task>.
    skill: Optional[str] = None


class ChatResponse(BaseModel):
    assistant_message: str = ""
    session_id: str = ""
    error: Optional[str] = None


class SessionCreateRequest(BaseModel):
    workspace: str
    title: str = "New Session"


class SessionUpdateRequest(BaseModel):
    # Workspace is immutable: forbid any extra field (notably "workspace")
    # so attempts to mutate it via PATCH are rejected with 422.
    model_config = ConfigDict(extra="forbid")
    title: str


class SessionResponse(BaseModel):
    session_id: str
    title: str
    workspace: str = ""
    created_at: str
    updated_at: str
    message_count: int = 0
    compacted_up_to: int = 0
    # Typed message history so the UI can render the agent's process
    # (user / assistant / tool_call / tool_result) distinctly.
    messages: list[dict[str, Any]] = Field(default_factory=list)


class AttachmentResponse(BaseModel):
    attachment_id: str
    filename: str
    mime_type: str = "application/octet-stream"
    size: int = 0
    created_at: str = ""
    session_id: str
    # Provenance: how the file entered the session (web_upload/file_command/paste/drag_drop)
    source: str = "web_upload"
    # Local path for /file-sourced attachments; None for web/paste/drag
    original_path: Optional[str] = None


class ErrorResponse(BaseModel):
    error: str
    detail: str = ""
