from pathlib import Path

from agent.sessions.session import Session
from agent.memory.memory_store import MemoryStore


SYSTEM_PROMPT_PATH = Path("config/system_prompt.md")
SOUL_PATH = Path("config/soul.md")


class ContextBuildError(Exception):
    """Raised when context building fails."""
    pass


class ContextBuilder:
    """Builds the full message context for LLM requests.

    Output order: System Prompt → Soul → Memory → Conversation messages.
    """

    def __init__(self) -> None:
        self._system_prompt = self._loadFile(SYSTEM_PROMPT_PATH, "system_prompt.md")
        self._soul = self._loadFile(SOUL_PATH, "soul.md")
        self._memory_store = MemoryStore()

    def _loadFile(self, path: Path, name: str) -> str:
        if not path.exists():
            raise ContextBuildError(f"{name} not found")
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ContextBuildError(f"Failed to read {name}: {e}")

    def build(self, session: Session) -> list[dict]:
        """Build the complete message list for an LLM request.

        Args:
            session: The session to build context for.

        Returns:
            A list of message dicts in order: system prompt, soul,
            memory entries, conversation history.
        """
        messages: list[dict] = []

        # System prompt and soul
        messages.append({"role": "system", "content": self._system_prompt})
        messages.append({"role": "system", "content": self._soul})

        # Memory entries
        memories = self._memory_store.list()
        for mem in memories:
            messages.append({"role": "system", "content": f"[Memory] {mem.content}"})

        # Conversation messages
        messages.extend(session.conversation.messages())

        return messages
