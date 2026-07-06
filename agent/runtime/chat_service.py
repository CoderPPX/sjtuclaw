from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder
from agent.context.compaction_manager import CompactionManager
from agent.providers.llm_client import LLMClient, LLMError


class ChatService:
    """Coordinates SessionManager, ContextBuilder, CompactionManager, and LLMClient.

    Before each LLM request, the CompactionManager checks if compaction
    is needed based on token count. Context is built by ContextBuilder.
    """

    def __init__(
        self,
        session_manager: SessionManager,
        llm_client: LLMClient,
        context_builder: ContextBuilder,
        compaction_manager: CompactionManager,
    ) -> None:
        self._session_manager = session_manager
        self._llm_client = llm_client
        self._context_builder = context_builder
        self._compaction_manager = compaction_manager

    def send(self, user_text: str) -> str:
        """Send a user message and get an assistant response.

        Steps:
        1. Append user message to session conversation
        2. Build context for token estimation
        3. Compact if needed via CompactionManager
        4. Rebuild final context (with summary + recent turns)
        5. Send to LLM
        6. Append assistant response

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

        # Build context for compaction check
        try:
            context_messages = self._context_builder.build(session)
        except Exception:
            raise

        # Compact if needed
        self._compaction_manager.compactIfNeeded(session, context_messages)

        # Rebuild final context after possible compaction
        try:
            final_messages = self._context_builder.build(session)
            reply = self._llm_client.chat(final_messages)
        except LLMError:
            raise

        conversation.appendAssistant(reply)
        session.touch()
        return reply
