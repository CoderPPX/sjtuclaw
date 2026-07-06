from pathlib import Path

from agent.sessions.session import Session
from agent.memory.memory_store import MemoryStore
from agent.context.runtime_config import RuntimeConfig
from agent.runtime.messages import (
    BaseMessage, SystemMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)


SYSTEM_PROMPT_PATH = Path("config/system_prompt.md")
SOUL_PATH = Path("config/soul.md")


class ContextBuildError(Exception):
    """Raised when context building fails."""
    pass


class ContextBuilder:
    """Builds the full message context for LLM requests.

    Output order: System Prompt → Soul → Memory → Summary → Recent Turns.
    Recent Turns are the last N complete turns (N from runtime config).
    Turns compacted into Summary are excluded from the output.
    Returns internal BaseMessage objects for use with ProviderAdapter.
    """

    def __init__(self, runtime_config: RuntimeConfig) -> None:
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")
        self._memory_store = MemoryStore()
        self._runtime_config = runtime_config

    def _loadFile(self, path: Path, name: str) -> str:
        if not path.exists():
            raise ContextBuildError(f"{name} not found")
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ContextBuildError(f"Failed to read {name}: {e}")

    def build(self, session: Session) -> list[BaseMessage]:
        """Build the complete message list for an LLM request.

        Returns a list of internal BaseMessage objects, which can be
        converted to provider format by ProviderAdapter.
        """
        messages: list[BaseMessage] = []

        # System prompt and soul
        messages.append(SystemMessage(content=self._system_prompt))
        messages.append(SystemMessage(content=self._soul))

        # Memory entries
        memories = self._memory_store.list()
        for mem in memories:
            messages.append(SystemMessage(content=f"[Memory] {mem.content}"))

        # Summary (if available)
        if session.summary and not session.summary.is_empty:
            messages.append(SystemMessage(content=f"[Summary] {session.summary.content}"))

        # Recent Turns (from compacted_up_to onwards, limited to keep_recent_turns)
        all_msgs = session.conversation.getMessages()
        compacted_up_to = session.compacted_up_to
        uncompacted = all_msgs[compacted_up_to:]

        keep_turns = self._runtime_config.keep_recent_turns
        recent_msg_count = keep_turns * 2

        if len(uncompacted) > recent_msg_count:
            recent = uncompacted[-recent_msg_count:]
        else:
            recent = uncompacted

        messages.extend(recent)

        return messages
