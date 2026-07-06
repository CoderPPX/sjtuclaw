from agent.sessions.session_manager import SessionManager
from agent.providers.llm_client import LLMClient, LLMError


class ChatService:
    """Coordinates SessionManager and LLMClient for message exchange.

    All chat messages go into the current session managed by SessionManager.
    """

    def __init__(self, session_manager: SessionManager, llm_client: LLMClient) -> None:
        self._session_manager = session_manager
        self._llm_client = llm_client

    def send(self, user_text: str) -> str:
        """Send a user message and get an assistant response.

        The message is appended to the current session's conversation.
        The full conversation history is sent to the LLM.

        Args:
            user_text: The user's input text.

        Returns:
            The assistant's response text.

        Raises:
            LLMError: If the LLM request fails. The user message remains in
                history, but no assistant response is added.
        """
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")

        conversation = session.conversation
        conversation.appendUser(user_text)

        try:
            reply = self._llm_client.chat(conversation.messages())
        except LLMError:
            # User message stays; no assistant appended on failure
            raise

        conversation.appendAssistant(reply)
        session.touch()
        return reply
