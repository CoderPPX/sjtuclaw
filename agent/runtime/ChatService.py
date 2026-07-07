from typing import Callable

from agent.runtime.AgentRuntime import AgentRuntime
from agent.runtime.StreamEvents import RuntimeEvent
from agent.providers.LLMClient import LLMError
from agent.sessions.SessionManager import SessionManager


class ChatService:
    """Entry point for chat. Delegates to AgentRuntime."""

    def __init__(self, session_manager: SessionManager, agent_runtime: AgentRuntime) -> None:
        self._session_manager: SessionManager = session_manager
        self._agent_runtime: AgentRuntime = agent_runtime

    def send(self, user_text: str) -> str:
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")
        try:
            return self._agent_runtime.run(session.session_id, user_text)
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"Agent runtime failed: {e}") from e

    def sendStream(
        self,
        user_text: str,
        on_event: Callable[[RuntimeEvent], None],
    ) -> str:
        """Stream a chat turn, forwarding RuntimeEvents to on_event."""
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")
        try:
            return self._agent_runtime.runStream(session.session_id, user_text, on_event)
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"Agent runtime failed: {e}") from e

    def sendWithSkill(self, user_text: str, skill_name: str) -> str:
        """Send a message with an explicit skill applied."""
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")
        try:
            return self._agent_runtime.run(session.session_id, user_text, skill_name=skill_name)
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"Agent runtime failed: {e}") from e
