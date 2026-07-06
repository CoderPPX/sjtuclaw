from agent.sessions.session import Session
from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder
from agent.context.compaction_manager import CompactionManager
from agent.context.runtime_config import RuntimeConfig
from agent.providers.llm_client import LLMClient, LLMError
from agent.tools.tool_registry import ToolRegistry
from agent.tools.tool_executor import ToolExecutor
from agent.tools.tool_call import ToolCall
from agent.tools.tool_result import ToolResult
from agent.approval.approval_manager import ApprovalManager
from agent.runtime.messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)
from agent.skills.skill_usage import SkillUsageRecord, SkillUsageTracker


class AgentRuntime:
    """Provider-agnostic Agent Runtime with tool-calling loop and approval."""

    def __init__(
        self,
        session_manager: SessionManager,
        llm_client: LLMClient,
        context_builder: ContextBuilder,
        compaction_manager: CompactionManager,
        tool_registry: ToolRegistry,
        tool_executor: ToolExecutor,
        runtime_config: RuntimeConfig,
        approval_manager: ApprovalManager | None = None,
        workspace_manager: "WorkspaceManager | None" = None,
    ) -> None:
        self._session_manager = session_manager
        self._llm_client = llm_client
        self._context_builder = context_builder
        self._compaction_manager = compaction_manager
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._runtime_config = runtime_config
        self._approval_manager = approval_manager or ApprovalManager()
        self._workspace_manager = workspace_manager
        self._usage_tracker = SkillUsageTracker()
        self._skill_registry = None

    def setSkillRegistry(self, registry) -> None:
        self._skill_registry = registry

    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str:
        """Process a user message through the full agent loop.

        If skill_name is provided (explicit skill), the skill is loaded
        and injected into the context before the first LLM call.
        """
        session = self._session_manager.switch(session_id)
        if session is None:
            raise LLMError(f"Session not found: {session_id}")

        conversation = session.conversation

        # Explicit skill: load immediately
        if skill_name and self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                self._context_builder.setSelectedSkill(skill_name)

        # Set session context for tool execution
        self._tool_executor.setSessionId(session_id)

        # Append user message
        conversation.addMessage(UserMessage(content=user_message))

        max_iterations = self._runtime_config.max_tool_iterations

        for _ in range(max_iterations):
            final_messages = self._context_builder.build(session)
            self._compaction_manager.compactIfNeeded(session, final_messages)
            final_messages = self._context_builder.build(session)

            tool_defs = self._tool_registry.definitions()

            try:
                response = self._llm_client.chat(final_messages, tool_defs)
            except LLMError:
                raise

            if response.assistant_message:
                conversation.addMessage(
                    AssistantMessage(content=response.assistant_message)
                )

            if response.tool_calls:
                for tc in response.tool_calls:
                    conversation.addMessage(
                        ToolCallMessage(
                            content=response.assistant_message,
                            tool_call_id=tc.tool_call_id,
                            tool_name=tc.tool_name,
                            arguments=tc.arguments,
                        )
                    )

                # Check for select_skill
                for tc in response.tool_calls:
                    if tc.tool_name == "select_skill":
                        self._handleSelectSkill(session_id, tc, conversation)
                        # Skill loaded, continue the loop with context rebuilt
                        break

                for tc in response.tool_calls:
                    # select_skill is handled above, skip execution here
                    if tc.tool_name == "select_skill":
                        continue
                    result = self._executeWithApproval(session_id, tc, conversation)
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
                continue

            # No tool calls — final
            session.touch()
            self._context_builder.setSelectedSkill(None)  # Clear skill for next turn
            return response.assistant_message

        error_msg = f"Agent loop exceeded max_tool_iterations ({max_iterations})"
        conversation.addMessage(AssistantMessage(content=f"[Error] {error_msg}"))
        session.touch()
        return error_msg

    def _handleSelectSkill(self, session_id: str, tc: ToolCall, conversation) -> None:
        """Handle select_skill tool call: load skill context, record usage."""
        skill_name = tc.arguments.get("skill_name", "")
        reason = tc.arguments.get("reason", "")

        # Record usage
        self._usage_tracker.record(SkillUsageRecord(
            skill_name=skill_name,
            session_id=session_id,
            source="auto",
            user_task="",
            reason=reason,
        ))

        # Set skill in context builder
        if self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                self._context_builder.setSelectedSkill(skill_name)
            else:
                conversation.addMessage(
                    ToolResultMessage(
                        tool_call_id=tc.tool_call_id,
                        tool_name="select_skill",
                        content=f"Skill not found: {skill_name}",
                        result=f"Skill not found: {skill_name}",
                        is_error=True,
                    )
                )

    def _executeWithApproval(self, session_id: str, tc: ToolCall, conversation) -> ToolResult:
        am = self._approval_manager
        if not am.requiresApproval(tc.tool_name):
            return self._tool_executor.execute(tc)

        approval = am.createApproval(
            session_id=session_id,
            tool_call_id=tc.tool_call_id,
            tool_name=tc.tool_name,
            arguments=tc.arguments,
        )

        if approval.status == "rejected":
            return ToolResult(
                tool_call_id=tc.tool_call_id,
                tool_name=tc.tool_name,
                result=f"Approval rejected for {tc.tool_name}",
                is_error=True,
            )
        return self._tool_executor.execute(tc)
