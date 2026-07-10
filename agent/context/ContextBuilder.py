from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from agent.sessions.Session import Session
from agent.memory.MemoryStore import MemoryStore
from agent.context.RuntimeConfig import RuntimeConfig
from agent.runtime.Messages import BaseMessage, SystemMessage

if TYPE_CHECKING:
    from agent.skills.SkillRegistry import SkillRegistry
    from agent.attachments.AttachmentService import AttachmentService


SYSTEM_PROMPT_PATH = Path("config/system_prompt.md")
SOUL_PATH = Path("config/soul.md")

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

    def presentNewAttachments(self, session: Session) -> None:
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
        for a in self._attachment_service.list(session.session_id):
            if a.attachment_id in session.presented_attachment_ids:
                continue
            session.conversation.addMessage(
                SystemMessage(content=self._attachmentPresentation(a, session.session_id))
            )
            session.markAttachmentPresented(a.attachment_id)

    def build(self, session: Session) -> list[BaseMessage]:
        messages: list[BaseMessage] = []

        # System prompt and soul
        messages.append(SystemMessage(content=self._system_prompt))
        messages.append(SystemMessage(content=self._soul))

        # Skill Index (lightweight: name + description only)
        if self._skill_registry:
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
            atts = self._attachment_service.list(session.session_id)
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
        if session.selected_skill and self._skill_registry:
            skill = self._skill_registry.get(session.selected_skill)
            if skill:
                messages.append(SystemMessage(content=skill.toContextBlock()))

        # Summary
        if session.summary and not session.summary.is_empty:
            messages.append(SystemMessage(content=f"[Summary] {session.summary.content}"))

        # Recent Turns
        all_msgs = session.conversation.getMessages()
        compacted_up_to = min(max(0, session.compacted_up_to), len(all_msgs))
        uncompacted = all_msgs[compacted_up_to:]
        keep_turns = self._runtime_config.keep_recent_turns
        recent_msg_count = keep_turns * 2
        recent = uncompacted[-recent_msg_count:] if len(uncompacted) > recent_msg_count else uncompacted
        messages.extend(recent)

        return messages
