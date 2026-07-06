from agent.sessions.session import Session
from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder
from agent.context.compaction_manager import CompactionManager
from agent.context.runtime_config import RuntimeConfig
from agent.providers.llm_client import LLMClient, LLMError
from agent.tools.tool_registry import ToolRegistry
from agent.tools.tool_executor import ToolExecutor
from agent.tools.tool_call import ToolCall
from agent.runtime.messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)


class AgentRuntime:
    """Provider-agnostic Agent Runtime with tool-calling loop.

    This is the central execution engine. It handles:
    - Appending user messages
    - Context compaction
    - Context building
    - LLM calls (via adapter)
    - Tool execution loop
    - Error handling

    The runtime does NOT know about OpenAI, Anthropic, or any
    specific provider — all conversion happens via ProviderAdapter.
    """

    def __init__(
        self,
        session_manager: SessionManager,
        llm_client: LLMClient,
        context_builder: ContextBuilder,
        compaction_manager: CompactionManager,
        tool_registry: ToolRegistry,
        tool_executor: ToolExecutor,
        runtime_config: RuntimeConfig,
    ) -> None:
        self._session_manager = session_manager
        self._llm_client = llm_client
        self._context_builder = context_builder
        self._compaction_manager = compaction_manager
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._runtime_config = runtime_config

    def run(self, session_id: str, user_message: str) -> str:
        """Process a user message through the full agent loop.

        Args:
            session_id: The session ID (passed to context/compaction).
            user_message: The user's input text.

        Returns:
            The final assistant response text.

        Raises:
            LLMError: If the LLM call fails irrecoverably.
        """
        # Get session (session_id is passed through for context)
        session = self._session_manager.switch(session_id)
        if session is None:
            raise LLMError(f"Session not found: {session_id}")

        conversation = session.conversation

        # 1. Append user message
        conversation.addMessage(UserMessage(content=user_message))

        max_iterations = self._runtime_config.max_tool_iterations

        for iteration in range(max_iterations):
            # 2. Build context
            context_messages = self._context_builder.build(session)

            # 3. Compact if needed
            self._compaction_manager.compactIfNeeded(session, context_messages)

            # 4. Rebuild final context after compaction
            final_messages = self._context_builder.build(session)

            # 5. Get tool definitions
            tool_defs = self._tool_registry.definitions()

            # 6. Call LLM
            try:
                response = self._llm_client.chat(final_messages, tool_defs)
            except LLMError as e:
                # LLM failed; user message stays, no assistant appended
                raise

            # 7. Handle response
            if response.assistant_message:
                conversation.addMessage(
                    AssistantMessage(content=response.assistant_message)
                )

            if response.tool_calls:
                # Add tool call messages to conversation
                for tc in response.tool_calls:
                    conversation.addMessage(
                        ToolCallMessage(
                            content=response.assistant_message,
                            tool_call_id=tc.tool_call_id,
                            tool_name=tc.tool_name,
                            arguments=tc.arguments,
                        )
                    )

                # Execute tools
                for tc in response.tool_calls:
                    result = self._tool_executor.execute(tc)
                    conversation.addMessage(
                        ToolResultMessage(
                            tool_call_id=result.tool_call_id,
                            tool_name=result.tool_name,
                            content=result.result,
                            result=result.result,
                            is_error=result.is_error,
                        )
                    )

                session.touch()
                # Continue loop for next LLM call with tool results
                continue

            # No tool calls — final response
            session.touch()
            return response.assistant_message

        # Max iterations exceeded
        error_msg = f"Agent loop exceeded max_tool_iterations ({max_iterations})"
        conversation.addMessage(AssistantMessage(content=f"[Error] {error_msg}"))
        session.touch()
        return error_msg
