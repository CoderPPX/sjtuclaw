from __future__ import annotations
from copy import copy
from pathlib import Path
from typing import Any
from pydantic_ai.messages import ModelMessage, ModelRequest, SystemPromptPart, ToolReturnPart
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.memory.MemoryStore import MemoryStore
from agent.documents.DocumentConfig import ImageConfig
from agent.attachments.ImageValidator import validateImage
from agent.conversations.Conversation import ConversationRecord

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "system_prompt.md"
SOUL_PATH = Path("config/soul.md")
_TEXT_MIME = ("text/", "application/json", "application/xml", "application/javascript", "application/x-yaml", "application/x-sh")
_INLINE_SIZE_CAP = 12000

class ContextBuildError(Exception):
    pass

class ContextBuilder:
    """Build native request views; canonical history is never converted to UI DTOs."""
    def __init__(self, runtime_config: RuntimeConfig) -> None:
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")
        self._memory_store = MemoryStore()
        self._runtime_config = runtime_config
        self._skill_registry = None
        self._attachment_service = None
        self._image_config = ImageConfig()
        self._token_estimator = TokenEstimator()

    def _loadFile(self, path: Path, name: str) -> str:
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as error:
            raise ContextBuildError(f"Failed to read {name}: {error}") from error

    def setSkillRegistry(self, registry: Any) -> None:
        self._skill_registry = registry

    def setAttachmentService(self, service: Any) -> None:
        self._attachment_service = service

    def setImageConfig(self, config: ImageConfig) -> None:
        self._image_config = config

    def validateImage(self, content: bytes, mime: str) -> None:
        validateImage(content, mime, self._image_config)

    def reload(self) -> None:
        self._soul = self._loadFile(SOUL_PATH, "soul.md")

    def _isInlineText(self, mime_type: str) -> bool:
        return any(mime_type.startswith(p) for p in _TEXT_MIME) or mime_type.endswith(("+xml", "+json"))

    def _attachmentPresentation(self, attachment: Any, owner_id: str) -> str:
        provenance = f"source={attachment.source}" + (f", path={attachment.original_path}" if attachment.original_path else "")
        lines = [f"[Attachment id={attachment.attachment_id}] {attachment.filename} ({attachment.size} bytes, {attachment.mime_type}, {provenance})"]
        if attachment.size <= _INLINE_SIZE_CAP and self._isInlineText(attachment.mime_type):
            data = self._attachment_service.loadContent(owner_id, attachment.attachment_id)
            if data is not None:
                return "\n".join([*lines, "```", data.decode("utf-8", errors="replace"), "```"])
        if attachment.mime_type.startswith("image/"):
            lines.append("图片附件：视觉模型会接收像素；非视觉模型不能查看图片。")
        else:
            lines.append(f"内容未内联。请调用 read_attachment(attachment_id={attachment.attachment_id})。")
        return "\n".join(lines)

    def presentNewAttachments(self, owner: ConversationRecord) -> None:
        if self._attachment_service is None:
            return
        for attachment in self._attachment_service.list(owner.owner_id):
            if attachment.attachment_id not in owner.presented_attachment_ids:
                owner.history.append(ModelRequest(parts=[SystemPromptPart(content=self._attachmentPresentation(attachment, owner.owner_id))]))
                owner.presented_attachment_ids.append(attachment.attachment_id)

    def build(self, owner: ConversationRecord, include_skills: bool = True) -> list[ModelMessage]:
        blocks = [self._system_prompt, self._soul]
        if include_skills and self._skill_registry:
            entries = self._skill_registry.index()
            if entries:
                blocks.append("[Available Skills]\n" + "\n".join(f"- {e['name']}: {e['description']}" for e in entries))
        blocks.extend(f"[Memory] {memory.content}" for memory in self._memory_store.list())
        if self._attachment_service:
            attachments = self._attachment_service.list(owner.owner_id)
            if attachments:
                blocks.append("[Attachments]\n" + "\n".join(
                    f"- [Attachment id={a.attachment_id}] {a.filename} ({a.size} bytes, {a.mime_type}, source={a.source}) - "
                    + ("视觉模型可查看图片" if a.mime_type.startswith("image/") else f"read_attachment(attachment_id={a.attachment_id})") for a in attachments))
        if include_skills and owner.selected_skill and self._skill_registry:
            skill = self._skill_registry.get(owner.selected_skill)
            if skill is not None:
                blocks.append(skill.toContextBlock())
        if owner.summary:
            blocks.append(f"[Summary] {owner.summary}")
        scaffold = [ModelRequest(parts=[SystemPromptPart(content=block)]) for block in blocks if block]
        return [*scaffold, *owner.history[owner.compacted_up_to:]]

    def boundToolResults(self, messages: list[ModelMessage]) -> list[ModelMessage]:
        count = sum(isinstance(part, ToolReturnPart) for message in messages for part in message.parts)
        if not count:
            return messages
        per_result = max(16, self._runtime_config.maxToolResultContextTokens // count)
        output = []
        for message in messages:
            clone = copy(message)
            clone.parts = list(message.parts)
            for index, part in enumerate(clone.parts):
                if isinstance(part, ToolReturnPart):
                    value = part.content if isinstance(part.content, str) else self._token_estimator._json(part.content)
                    bounded = self._token_estimator.truncateText(value, per_result)
                    if bounded != value:
                        clone.parts[index] = copy(part)
                        clone.parts[index].content = bounded
            output.append(clone)
        return output
