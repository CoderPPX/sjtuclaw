from agent.runtime.agent_runtime import AgentRuntime
from agent.providers.llm_client import LLMError
from agent.sessions.session_manager import SessionManager


class ChatService:
    """Entry point for CLI/CLI chat.

    Delegates all chat processing to AgentRuntime.
    """

    def __init__(
        self,
        session_manager: SessionManager,
        agent_runtime: AgentRuntime,
    ) -> None:
        self._session_manager = session_manager
        self._agent_runtime = agent_runtime

    def send(self, user_text: str) -> str:
        """Send a user message through the AgentRuntime.

        Args:
            user_text: The user's input text.

        Returns:
            The assistant's response text.

        Raises:
            LLMError: If processing fails.
        """
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")

        try:
            reply = self._agent_runtime.run(session.session_id, user_text)
            return reply
        except LLMError:
            raise
