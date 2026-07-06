from agent.runtime.agent_runtime import AgentRuntime
from agent.providers.llm_client import LLMError
from agent.sessions.session_manager import SessionManager


class ChatService:
    """Entry point for CLI chat. Delegates to AgentRuntime."""

    def __init__(self, session_manager: SessionManager, agent_runtime: AgentRuntime) -> None:
        self._session_manager = session_manager
        self._agent_runtime = agent_runtime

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
