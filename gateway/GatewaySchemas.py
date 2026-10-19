
from agent.UserMessages import LocalizedText
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Any, Literal, Optional

from agent.providers.ModelConfig import ModelSelection


class ConversationOwnerRequest(BaseModel):
    session_id: Optional[str] = None
    chat_id: Optional[str] = None
    context_type: Literal["session", "chat"] = "session"

    @model_validator(mode="after")
    def validateOwner(self):
        if self.session_id and self.chat_id:
            raise ValueError(LocalizedText('errors.ownerRequired', "Provide exactly one of session_id or chat_id"))
        if self.chat_id:
            self.context_type = "chat"
        if self.context_type == "chat":
            if not self.chat_id:
                raise ValueError(LocalizedText('errors.ownerRequired', "chat_id is required for Chat requests"))
        elif not self.session_id:
            raise ValueError(LocalizedText('errors.ownerRequired', "session_id is required for Session requests"))
        return self

    @property
    def ownerId(self) -> str:
        return self.chat_id if self.context_type == "chat" else self.session_id  # type: ignore[return-value]


class ChatRequest(ConversationOwnerRequest):
    message: str
    stream: bool = False
    # Optional explicit skill (README §9.3 mode 1) for /skill <name> <task>.
    skill: Optional[str] = None

    @model_validator(mode="after")
    def validateChatSkill(self):
        if self.context_type == "chat" and self.skill:
            raise ValueError(LocalizedText('command.chatRestricted', "Skills are not available in Chat"))
        return self


class ChatAbortRequest(ConversationOwnerRequest):
    run_id: str | None = None


class ChatResponse(BaseModel):
    assistant_message: str = ""
    session_id: str = ""
    chat_id: str = ""
    context_type: Literal["session", "chat"] = "session"
    error: Optional[str] = None
    error_ui: Optional[dict[str, Any]] = None


class ChatCreateRequest(BaseModel):
    title: str = "New Chat"
    model_selection: Optional[ModelSelection] = None


class ChatUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = None
    model_selection: Optional[ModelSelection] = None

    @model_validator(mode="after")
    def validateChange(self):
        if self.title is None and self.model_selection is None:
            raise ValueError(LocalizedText('errors.validation', "Provide title or model_selection"))
        return self


class ChatRecordResponse(BaseModel):
    chat_id: str
    title: str
    approval_mode: str = "ask"
    model_selection: Optional[ModelSelection] = None
    model_available: bool = True
    created_at: str
    updated_at: str
    message_count: int = 0
    compacted_up_to: int = 0
    messages: list[dict[str, Any]] = Field(default_factory=list)


class SessionCreateRequest(BaseModel):
    workspace: str
    title: str = "New Session"
    model_selection: Optional[ModelSelection] = None


class SessionUpdateRequest(BaseModel):
    # Workspace is immutable: forbid any extra field (notably "workspace")
    # so attempts to mutate it via PATCH are rejected with 422.
    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = None
    model_selection: Optional[ModelSelection] = None

    @model_validator(mode="after")
    def validateChange(self):
        if self.title is None and self.model_selection is None:
            raise ValueError(LocalizedText('errors.validation', "Provide title or model_selection"))
        return self


class SessionResponse(BaseModel):
    session_id: str
    title: str
    workspace: str = ""
    approval_mode: str = "ask"
    model_selection: Optional[ModelSelection] = None
    model_available: bool = True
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
    session_id: Optional[str] = None
    chat_id: Optional[str] = None
    # Provenance: how the file entered the session (web_upload/file_command/paste/drag_drop)
    source: str = "web_upload"
    # Local path for /file-sourced attachments; None for web/paste/drag
    original_path: Optional[str] = None


class ErrorResponse(BaseModel):
    error: str
    detail: str = ""
