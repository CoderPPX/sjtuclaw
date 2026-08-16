from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

from agent.memory.MemoryStore import MemoryStore
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.attachments.ImageValidator import ImageValidationError, isImageMime, validateImage
from agent.documents.DocumentConfig import ImageConfig
from agent.runtime.Messages import (
    BaseMessage,
    ImageContent,
    SystemMessage,
    ToolResultMessage,
    UserMessage,
)

if TYPE_CHECKING:
    from agent.skills.SkillRegistry import SkillRegistry
    from agent.attachments.AttachmentService import AttachmentService


SYSTEM_PROMPT_PATH = Path("config/system_prompt.md")
SOUL_PATH = Path("config/soul.md")

# Prepended (as a leading SystemMessage) to the very front of the context when
# the active model does not declare vision support. Kept here in the agent
# layer on purpose — this is runtime capability handling, not part of the
# user-editable system_prompt.md.
VISION_CONSTRAINT = (
    "注意:当前模型不支持视觉输入,对话中的图片不会包含在请求中。"
    "若用户要求你查看或描述图片,请说明你无法查看,并建议切换到支持多模态的模型。"
)

# Attachments whose content is inlined into the context (text-like, small).
_TEXT_MIME = ("text/", "application/json", "application/xml", "application/javascript",
              "application/x-yaml", "application/x-sh")
_INLINE_SIZE_CAP = 12000


class ContextBuildError(Exception):
    pass


class ContextBuilder:
    """Builds the full message context for LLM requests.

    Output order: System Prompt → Soul → Skill Index → Memory → Selected Skill → Summary → Recent Turns.
    """

    def __init__(self, runtime_config: RuntimeConfig) -> None:
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")
        self._memory_store = MemoryStore()
        self._runtime_config = runtime_config
        self._skill_registry = None  # Set by main
        self._attachment_service: "AttachmentService | None" = None  # Set by bridge
        self._image_config: ImageConfig = ImageConfig()  # Multimodal image limits
        self._token_estimator = TokenEstimator()

    def _loadFile(self, path: Path, name: str) -> str:
        if not path.exists():
            raise ContextBuildError(f"{name} not found")
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ContextBuildError(f"Failed to read {name}: {e}")

    def setSkillRegistry(self, registry: SkillRegistry) -> None:
        self._skill_registry = registry

    def setAttachmentService(self, service: "AttachmentService") -> None:
        """Inject the AttachmentService (for listing + inlining attachments)."""
        self._attachment_service = service

    def attachmentService(self) -> "AttachmentService | None":
        """Expose the AttachmentService (AgentRuntime uses it for image binding)."""
        return self._attachment_service

    def setImageConfig(self, config: ImageConfig) -> None:
        """Inject image-input limits (MIME allow-list, size cap) for multimodal."""
        self._image_config = config

    def reload(self) -> None:
        """Re-read system_prompt.md and soul.md from disk (used by Settings)."""
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")

    def _isInlineText(self, mime_type: str) -> bool:
        """True if a text-like attachment should be inlined.

        MIME-only gate; the caller decodes with errors='replace' so non-UTF-8
        text (e.g. Latin-1) still inlines instead of being demoted to metadata.
        """
        return (any(mime_type.startswith(p) for p in _TEXT_MIME)
                or mime_type.endswith("+xml") or mime_type.endswith("+json"))

    def _attachmentPresentation(self, a, session_id: str) -> str:
        """One-time presentation of an attachment: metadata + inlined text (small/
        text); binary/large (or unreadable) get metadata only AND an explicit
        read_attachment instruction - the docstring's intent, now surfaced to the
        model so it knows how to read a non-inlined file instead of falling back
        to search_file/list_dir."""
        provenance = f"source={a.source}" + (f", path={a.original_path}" if a.original_path else "")
        lines = [f"[Attachment id={a.attachment_id}] {a.filename} "
                 f"({a.size} bytes, {a.mime_type}, {provenance})"]
        inlined = False
        if a.size <= _INLINE_SIZE_CAP and self._isInlineText(a.mime_type):
            content = self._attachment_service.loadContent(session_id, a.attachment_id)
            if content is not None:
                lines.append("```")
                lines.append(content.decode("utf-8", errors="replace"))
                lines.append("```")
                inlined = True
        if not inlined:
            # Not inlined (too large, binary, or content missing): tell the model
            # exactly how to read it rather than leaving a bare metadata line.
            lines.append(
                f"内容未内联。读取此文件请调用 read_attachment 工具，"
                f"参数 attachment_id={a.attachment_id}。"
            )
        return "\n".join(lines)

    def presentNewAttachments(self, session: Any) -> None:
        """Present each not-yet-presented attachment ONCE as a conversation
        SystemMessage, so it participates in compaction like any history
        (README §6.5 + §4). Tracked on the session - never re-presented after
        compaction/restart.

        Call this BEFORE appending the user's message (AgentRuntime._prepare)
        so the presentation precedes the question chronologically. build() no
        longer presents; it only assembles context (plus the always-on manifest).
        """
        if self._attachment_service is None:
            return
        for a in self._attachment_service.list(session.sessionId):
            if a.attachment_id in session.presentedAttachmentIds:
                continue
            session.conversation.addMessage(
                SystemMessage(content=self._attachmentPresentation(a, session.sessionId))
            )
            session.markAttachmentPresented(a.attachment_id)

    def build(self, session: Any, include_skills: bool = True) -> list[BaseMessage]:
        messages: list[BaseMessage] = []

        # System prompt and soul
        messages.append(SystemMessage(content=self._system_prompt))
        messages.append(SystemMessage(content=self._soul))

        # Skill Index (lightweight: name + description only)
        if include_skills and self._skill_registry:
            index = self._skill_registry.index()
            if index:
                lines = []
                for entry in index:
                    lines.append(f"- {entry['name']}: {entry['description']}")
                messages.append(SystemMessage(content="[Available Skills]\n" + "\n".join(lines)))

        # Memory entries
        memories = self._memory_store.list()
        for mem in memories:
            messages.append(SystemMessage(content=f"[Memory] {mem.content}"))

        # Always-on attachment manifest (ephemeral, NOT persisted to the
        # conversation): one metadata line per attachment + how to read it. This
        # guarantees the model always knows which attachments exist and their
        # ids, even after the one-time inlined presentation (added by
        # presentNewAttachments) is compacted out of the recent-turns window.
        # Bounded: one line per attachment, no content; not subject to the
        # once-only rule (it is rebuilt every turn, never enters the conversation
        # so it cannot disturb compacted_up_to).
        if self._attachment_service is not None:
            atts = self._attachment_service.list(session.sessionId)
            if atts:
                mlines = [
                    f"- [Attachment id={a.attachment_id}] {a.filename} "
                    f"({a.size} bytes, {a.mime_type}, source={a.source})"
                    f" - 调用 read_attachment(attachment_id={a.attachment_id}) 读取内容"
                    for a in atts
                ]
                messages.append(SystemMessage(content="[Attachments]\n" + "\n".join(mlines)))

        # Selected Skill (full content) - read from the session (per-run, not a
        # shared singleton) so concurrent runs don't race on skill context.
        if include_skills and session.selectedSkill and self._skill_registry:
            skill = self._skill_registry.get(session.selectedSkill)
            if skill:
                messages.append(SystemMessage(content=skill.toContextBlock()))

        # Summary
        if session.summary and not session.summary.isEmpty:
            messages.append(SystemMessage(content=f"[Summary] {session.summary.content}"))

        # Every uncompacted turn.  Compaction is the only component allowed to
        # advance the history cursor.  Applying an independent recent-window
        # slice here used to hide older messages before they had entered the
        # Summary and also made CompactionManager estimate an incomplete
        # context.
        all_msgs = session.conversation.getMessages()
        compacted_up_to = min(max(0, session.compactedUpTo), len(all_msgs))
        uncompacted = all_msgs[compacted_up_to:]
        messages.extend(uncompacted)

        # Multimodal: hydrate image bytes onto UserMessages that have image
        # attachment_ids (transient, never persisted). Non-images stay as the
        # always-on manifest above. (plan §2.1, §4.8)
        self._hydrateImages(messages, session.sessionId)

        return messages

    def boundToolResults(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        """Bound provider-visible tool output without mutating persisted history.

        The complete ToolResultMessage remains in Conversation/JSON for audit
        and later compaction.  Only the transient request view is cloned with a
        token-bounded result.  The total budget is divided across all visible
        tool results so a multi-tool chain cannot multiply it without bound.
        """
        tool_results = [m for m in messages if isinstance(m, ToolResultMessage)]
        if not tool_results:
            return messages
        total_budget = self._runtime_config.maxToolResultContextTokens
        per_result = max(16, total_budget // len(tool_results))
        bounded: list[BaseMessage] = []
        for message in messages:
            if not isinstance(message, ToolResultMessage):
                bounded.append(message)
                continue
            result = self._token_estimator.truncateText(message.result, per_result)
            if result == message.result:
                bounded.append(message)
                continue
            bounded.append(ToolResultMessage(
                content=result,
                tool_call_id=message.toolCallId,
                tool_name=message.toolName,
                result=result,
                is_error=message.isError,
                timestamp=message.timestamp,
            ))
        return bounded

    def _hydrateImages(self, messages: list[BaseMessage], session_id: str) -> None:
        """Load image bytes for each UserMessage's image attachment_ids."""
        if self._attachment_service is None:
            return
        for msg in messages:
            if not isinstance(msg, UserMessage) or not msg.attachmentIds:
                continue
            images: list[ImageContent] = []
            for aid in msg.attachmentIds:
                att = self._attachment_service.get(session_id, aid)
                if att is None or not isImageMime(att.mime_type, self._image_config):
                    continue
                content = self._attachment_service.loadContent(session_id, aid)
                if content is None:
                    continue
                try:
                    validateImage(content, att.mime_type, self._image_config)
                except ImageValidationError:
                    continue
                images.append(ImageContent(mime_type=att.mime_type, data=content))
            msg.setImages(images)
