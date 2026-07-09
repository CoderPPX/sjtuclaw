from agent.sessions.Session import Session
from agent.sessions.SessionManager import SessionManager
from agent.context.ContextBuilder import ContextBuilder
from agent.context.CompactionManager import CompactionManager
from agent.context.RuntimeConfig import RuntimeConfig
from agent.providers.LLMClient import LLMClient, LLMError
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.ToolExecutor import ToolExecutor
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.approval.ApprovalManager import ApprovalManager
from agent.runtime.Messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)
from typing import Any, Callable

from agent.skills.SkillUsageTracker import SkillUsageRecord, SkillUsageTracker
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent, AssistantDoneEvent, ToolCallEvent, ToolResultEvent,
    StatusEvent, RuntimeEvent,
)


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

    def usageTracker(self) -> SkillUsageTracker:
        """Expose the skill-usage tracker (for the /skill usage command)."""
        return self._usage_tracker

    def setLlmClient(self, llm_client: LLMClient) -> None:
        """Swap the active LLM client (used when the default model changes)."""
        self._llm_client = llm_client

    def _touchAndPersist(self, session: Any, session_id: str) -> None:
        """Mark the session updated and persist it so its history survives a restart."""
        session.touch()
        self._session_manager.save(session_id)

    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str:
        """Process a user message through the full agent loop.

        If skill_name is provided (explicit skill), the skill is loaded
        and injected into the context before the first LLM call.
        """
        session = self._session_manager.switch(session_id)
        if session is None:
            raise LLMError(f"Session not found: {session_id}")

        # Re-establish the in-memory workspace binding for this session
        # (the path is persisted on the session; the binding is in-memory).
        if self._workspace_manager is not None and session.workspace_path:
            self._workspace_manager.ensureBound(session.session_id, session.workspace_path)

        conversation = session.conversation

        # Explicit skill: load immediately
        if skill_name and self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                self._context_builder.setSelectedSkill(skill_name)
                # Record explicit skill usage (auto-selected skills are recorded
                # in _handleSelectSkill). README §9.4: usage is saved per session.
                self._usage_tracker.record(SkillUsageRecord(
                    skill_name=skill_name, session_id=session_id,
                    source="explicit", user_task=user_message,
                ))

        # Set session context for tool execution
        self._tool_executor.setSessionId(session_id)

        # Append user message
        conversation.addMessage(UserMessage(content=user_message))
        self._touchAndPersist(session, session_id)

        per_turn_cap = self._runtime_config.max_tool_calls_per_turn

        while True:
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
                # README §5.8: cap the per-turn tool batch (default 5).
                for tc in response.tool_calls[:per_turn_cap]:
                    conversation.addMessage(
                        ToolCallMessage(
                            content=response.assistant_message,
                            tool_call_id=tc.tool_call_id,
                            tool_name=tc.tool_name,
                            arguments=tc.arguments,
                        )
                    )

                # Check for select_skill
                for tc in response.tool_calls[:per_turn_cap]:
                    if tc.tool_name == "select_skill":
                        self._handleSelectSkill(session_id, tc, conversation)
                        # Skill loaded, continue the loop with context rebuilt
                        break

                for tc in response.tool_calls[:per_turn_cap]:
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

                self._touchAndPersist(session, session_id)
                continue

            # No tool calls — final
            self._touchAndPersist(session, session_id)
            self._context_builder.setSelectedSkill(None)  # Clear skill for next turn
            return response.assistant_message

    def runStream(
        self,
        session_id: str,
        user_message: str,
        on_event: Callable[[RuntimeEvent], None],
        skill_name: str | None = None,
    ) -> str:
        """Streaming variant of run(): emits events as the LLM produces text.

        Events (via on_event):
            StatusEvent("Streaming")         — before LLM stream starts
            AssistantDeltaEvent(text)        — each text fragment
            AssistantDoneEvent(full_text)    — when the LLM turn completes
            ToolCallEvent(...)               — when the LLM requests a tool
            ToolResultEvent(...)             — after a tool executes
            StatusEvent("Calling Tool") / StatusEvent("Idle")

        Tool calls are executed between streamed turns; the loop continues
        until the LLM produces a final assistant message with no tool calls.
        Returns the final assistant text.
        """
        session = self._session_manager.switch(session_id)
        if session is None:
            raise LLMError(f"Session not found: {session_id}")

        # Re-establish the in-memory workspace binding for this session
        # (the path is persisted on the session; the binding is in-memory).
        if self._workspace_manager is not None and session.workspace_path:
            self._workspace_manager.ensureBound(session.session_id, session.workspace_path)

        conversation = session.conversation

        if skill_name and self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                self._context_builder.setSelectedSkill(skill_name)
                # Record explicit skill usage (auto-selected skills are recorded
                # in _handleSelectSkill). README §9.4: usage is saved per session.
                self._usage_tracker.record(SkillUsageRecord(
                    skill_name=skill_name, session_id=session_id,
                    source="explicit", user_task=user_message,
                ))

        self._tool_executor.setSessionId(session_id)
        conversation.addMessage(UserMessage(content=user_message))
        self._touchAndPersist(session, session_id)

        per_turn_cap = self._runtime_config.max_tool_calls_per_turn

        while True:
            final_messages = self._context_builder.build(session)
            self._compaction_manager.compactIfNeeded(session, final_messages)
            final_messages = self._context_builder.build(session)
            tool_defs = self._tool_registry.definitions()

            on_event(StatusEvent(status="Streaming"))
            text_buf: list[str] = []
            tool_calls: list[ToolCall] = []

            try:
                for delta in self._llm_client.chatStream(final_messages, tool_defs):
                    if delta.type == "text":
                        text_buf.append(delta.text)
                        on_event(AssistantDeltaEvent(text=delta.text))
                    elif delta.type == "tool_call":
                        tool_calls.append(ToolCall(
                            tool_call_id=delta.tool_call_id,
                            tool_name=delta.tool_name,
                            arguments=delta.arguments,
                        ))
                    # "done" ends the stream; tool_calls collected above
            except LLMError:
                raise

            full_text = "".join(text_buf)
            if full_text:
                conversation.addMessage(AssistantMessage(content=full_text))
            on_event(AssistantDoneEvent(text=full_text))

            if tool_calls:
                # README §5.8: cap the per-turn tool batch (default 5).
                for tc in tool_calls[:per_turn_cap]:
                    conversation.addMessage(ToolCallMessage(
                        content=full_text,
                        tool_call_id=tc.tool_call_id,
                        tool_name=tc.tool_name,
                        arguments=tc.arguments,
                    ))
                # select_skill special-case
                for tc in tool_calls[:per_turn_cap]:
                    if tc.tool_name == "select_skill":
                        self._handleSelectSkill(session_id, tc, conversation)
                # Emit tool call events to the stream
                for tc in tool_calls[:per_turn_cap]:
                    if tc.tool_name != "select_skill":
                        on_event(ToolCallEvent(tool_call_id=tc.tool_call_id, tool_name=tc.tool_name, arguments=tc.arguments))
                # Execute tools (skip select_skill)
                for tc in tool_calls[:per_turn_cap]:
                    if tc.tool_name == "select_skill":
                        continue
                    on_event(StatusEvent(status="Calling Tool"))
                    result = self._executeWithApproval(session_id, tc, conversation)
                    conversation.addMessage(ToolResultMessage(
                        tool_call_id=result.tool_call_id,
                        tool_name=result.tool_name,
                        content=result.result,
                        result=result.result,
                        is_error=result.is_error,
                    ))
                    on_event(ToolResultEvent(
                        tool_call_id=result.tool_call_id,
                        tool_name=result.tool_name,
                        result=result.result,
                        is_error=result.is_error,
                    ))
                self._touchAndPersist(session, session_id)
                continue  # next LLM turn with tool results

            # No tool calls — final
            self._touchAndPersist(session, session_id)
            self._context_builder.setSelectedSkill(None)
            on_event(StatusEvent(status="Idle"))
            return full_text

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
