from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder
from agent.providers.llm_client import LLMClient, LLMError


class ChatService:
    """Coordinates SessionManager, ContextBuilder, and LLMClient.

    All messages are built through ContextBuilder before sending to the LLM.
    """

    def __init__(
        self,
        session_manager: SessionManager,
        llm_client: LLMClient,
        context_builder: ContextBuilder,
    ) -> None:
        self._session_manager = session_manager
        self._llm_client = llm_client
        self._context_builder = context_builder

    def send(self, user_text: str) -> str:
        """Send a user message and get an assistant response.

        The message is appended to the current session's conversation.
        Context is built by ContextBuilder and sent to the LLM.

        Args:
            user_text: The user's input text.

        Returns:
            The assistant's response text.

        Raises:
            LLMError: If the LLM request fails.
        """
        session = self._session_manager.current()
        if session is None:
            raise LLMError("No active session")

        conversation = session.conversation
        conversation.appendUser(user_text)

        try:
            messages = self._context_builder.build(session)
            reply = self._llm_client.chat(messages)
        except LLMError:
            raise

        conversation.appendAssistant(reply)
        session.touch()
        return reply
