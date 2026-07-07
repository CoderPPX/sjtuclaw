from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from agent.sessions.Session import Session
from agent.memory.MemoryStore import MemoryStore
from agent.context.RuntimeConfig import RuntimeConfig
from agent.runtime.Messages import BaseMessage, SystemMessage

if TYPE_CHECKING:
    from agent.skills.SkillRegistry import SkillRegistry


SYSTEM_PROMPT_PATH = Path("config/system_prompt.md")
SOUL_PATH = Path("config/soul.md")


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
        self._selected_skill_name: str | None = None

    def _loadFile(self, path: Path, name: str) -> str:
        if not path.exists():
            raise ContextBuildError(f"{name} not found")
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ContextBuildError(f"Failed to read {name}: {e}")

    def setSkillRegistry(self, registry: SkillRegistry) -> None:
        self._skill_registry = registry

    def reload(self) -> None:
        """Re-read system_prompt.md and soul.md from disk (used by Settings)."""
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")

    def setSelectedSkill(self, skill_name: str | None) -> None:
        self._selected_skill_name = skill_name

    @property
    def selectedSkill(self) -> str | None:
        return self._selected_skill_name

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

        # Selected Skill (full content)
        if self._selected_skill_name and self._skill_registry:
            skill = self._skill_registry.get(self._selected_skill_name)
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
