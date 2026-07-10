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
from agent.tools.ToolDefinition import SAFETY_READ_ONLY
from agent.approval.ApprovalManager import ApprovalManager
from agent.runtime.Messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)
from typing import Any, Callable
import sys

from agent.skills.SkillUsageTracker import SkillUsageRecord, SkillUsageTracker
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent, AssistantDoneEvent, ToolCallEvent, ToolResultEvent,
    StatusEvent, ApprovalRequiredEvent, RuntimeEvent,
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
        if not self._session_manager.save(session_id):
            # save() swallows SessionStoreError -> False; surface it so a
            # persistence failure isn't silent (history may not survive restart).
            print(f"Warning: failed to persist session {session_id[:8]}... "
                  f"(history may not survive restart)", file=sys.stderr)

    # ── Public entry points (thin wrappers over the shared loop) ────────────

    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str:
        """Process a user message through the full agent loop (non-streaming).

        If skill_name is provided (explicit skill), the skill is loaded and
        injected into the context before the first LLM call.
        """
        session = self._prepare(session_id, user_message, skill_name)
        return self._runLoop(session, session_id, session.conversation, None)

    def runStream(
        self,
        session_id: str,
        user_message: str,
        on_event: Callable[[RuntimeEvent], None],
        skill_name: str | None = None,
    ) -> str:
        """Streaming variant of run(): emits events as the LLM produces text.

        Events (via on_event): StatusEvent("Streaming") before the stream,
        AssistantDeltaEvent per text fragment, AssistantDoneEvent when the turn
        completes, ToolCallEvent/ToolResultEvent around tool execution, and
        StatusEvent("Idle") at the end. Tool calls run between streamed turns;
        the loop continues until a final assistant message with no tool calls.
        """
        session = self._prepare(session_id, user_message, skill_name)
        return self._runLoop(session, session_id, session.conversation, on_event)

    # ── Shared internals ────────────────────────────────────────────────────

    def _prepare(self, session_id: str, user_message: str, skill_name: str | None):
        """Shared prologue: load session, rebind workspace, load explicit skill,
        set the tool-executor session, append the user message, and persist."""
        # loadOrGet: load/return the session without mutating the global
        # current-session pointer (prevents concurrent runs from racing on
        # _current_session_id). The web always sends explicit session_id;
        # ChatService.send (the only current() consumer) is dead CLI code.
        session = self._session_manager.loadOrGet(session_id)
        if session is None:
            raise LLMError(f"Session not found: {session_id}")

        # Re-establish the in-memory workspace binding for this session
        # (the path is persisted on the session; the binding is in-memory).
        if self._workspace_manager is not None and session.workspace_path:
            self._workspace_manager.ensureBound(session.session_id, session.workspace_path)

        # Explicit skill: load immediately + record usage (README §9.4).
        # Auto-selected skills (via the select_skill tool) are recorded in
        # _handleSelectSkill.
        if skill_name and self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                session.selected_skill = skill_name
                self._usage_tracker.record(SkillUsageRecord(
                    skill_name=skill_name, session_id=session_id,
                    source="explicit", user_task=user_message,
                ))

        # Present any not-yet-presented attachments BEFORE the user's message, so
        # the attachment presentation precedes the question chronologically
        # (ContextBuilder.presentNewAttachments is once-only, persisted on the
        # session). Done here (shared by run/runStream) so both paths see it.
        self._context_builder.presentNewAttachments(session)
        session.conversation.addMessage(UserMessage(content=user_message))
        self._touchAndPersist(session, session_id)
        return session

    def _callLLM(self, final_messages, tool_defs, on_event):
        """Call the LLM. Returns (assistant_text, tool_calls).

        on_event=None -> non-streaming chat(); otherwise streams deltas.
        """
        if on_event is None:
            response = self._llm_client.chat(final_messages, tool_defs)
            return response.assistant_message, response.tool_calls
        on_event(StatusEvent(status="Streaming"))
        text_buf: list[str] = []
        tool_calls: list[ToolCall] = []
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
        return "".join(text_buf), tool_calls

    def _runLoop(self, session, session_id: str, conversation, on_event) -> str:
        """The single agent loop. on_event=None for run() semantics, else stream.

        README §5.8: no total iteration cap; the per-turn tool batch is capped
        (max_tool_calls_per_turn). select_skill is a meta-tool that loads skill
        context (no tool_result); all other tools execute and feed results back.
        """
        per_turn_cap = self._runtime_config.max_tool_calls_per_turn
        while True:
            final_messages = self._context_builder.build(session)
            self._compaction_manager.compactIfNeeded(session, final_messages)
            final_messages = self._context_builder.build(session)
            tool_defs = self._tool_registry.definitions()

            try:
                assistant_text, tool_calls = self._callLLM(final_messages, tool_defs, on_event)
            except LLMError:
                raise

            if on_event:
                on_event(AssistantDoneEvent(text=assistant_text))

            if tool_calls:
                # README §5.8: cap the per-turn tool batch (default 5).
                batch = tool_calls[:per_turn_cap]
                for tc in batch:
                    conversation.addMessage(ToolCallMessage(
                        content=assistant_text,
                        tool_call_id=tc.tool_call_id,
                        tool_name=tc.tool_name,
                        arguments=tc.arguments,
                    ))
                # select_skill loads skill context (meta-tool, no tool_result)
                for tc in batch:
                    if tc.tool_name == "select_skill":
                        self._handleSelectSkill(session, tc, conversation)
                # Emit tool-call events to the stream (skip select_skill)
                if on_event:
                    for tc in batch:
                        if tc.tool_name != "select_skill":
                            on_event(ToolCallEvent(
                                tool_call_id=tc.tool_call_id,
                                tool_name=tc.tool_name,
                                arguments=tc.arguments,
                            ))
                # Execute non-select_skill tools (skip select_skill)
                for tc in batch:
                    if tc.tool_name == "select_skill":
                        continue
                    if on_event:
                        on_event(StatusEvent(status="Calling Tool"))
                    tc.session_id = session_id  # per-call, not singleton (concurrency-safe)
                    result = self._executeWithApproval(session_id, tc, conversation, on_event)
                    conversation.addMessage(ToolResultMessage(
                        tool_call_id=result.tool_call_id,
                        tool_name=result.tool_name,
                        content=result.result,
                        result=result.result,
                        is_error=result.is_error,
                    ))
                    if on_event:
                        on_event(ToolResultEvent(
                            tool_call_id=result.tool_call_id,
                            tool_name=result.tool_name,
                            result=result.result,
                            is_error=result.is_error,
                        ))
                self._touchAndPersist(session, session_id)
                continue  # next LLM turn with tool results

            # No tool calls - final
            if assistant_text:
                conversation.addMessage(AssistantMessage(content=assistant_text))
            self._touchAndPersist(session, session_id)
            session.selected_skill = None  # Clear skill for next turn
            if on_event:
                on_event(StatusEvent(status="Idle"))
            return assistant_text

    def _handleSelectSkill(self, session, tc: ToolCall, conversation) -> None:
        """Handle select_skill tool call: load skill context, record usage."""
        skill_name = tc.arguments.get("skill_name", "")
        reason = tc.arguments.get("reason", "")

        # Record usage
        self._usage_tracker.record(SkillUsageRecord(
            skill_name=skill_name,
            session_id=session.session_id,
            source="auto",
            user_task="",
            reason=reason,
        ))

        # Set skill in context builder + ALWAYS append a tool_result (every
        # tool_call must have a matching tool_result before the next LLM turn,
        # else OpenAI/Anthropic reject the request).
        if self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                session.selected_skill = skill_name
                msg = f"Skill '{skill_name}' loaded" + (f": {reason}" if reason else "") + "."
                conversation.addMessage(
                    ToolResultMessage(
                        tool_call_id=tc.tool_call_id,
                        tool_name="select_skill",
                        content=msg,
                        result=msg,
                        is_error=False,
                    )
                )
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

    def _executeWithApproval(self, session_id: str, tc: ToolCall, conversation, on_event) -> ToolResult:
        am = self._approval_manager
        # Approval is driven by ToolDefinition.safety_level (single source of
        # truth), looked up from the registry - not a hardcoded name list.
        tool = self._tool_registry.get(tc.tool_name)
        safety = tool.definition.safety_level if tool is not None else SAFETY_READ_ONLY
        if not am.requiresApproval(safety):
            return self._tool_executor.execute(tc)

        approval = am.createApproval(
            session_id=session_id,
            tool_call_id=tc.tool_call_id,
            tool_name=tc.tool_name,
            arguments=tc.arguments,
        )

        # README §8.5: pause tool execution until the user decides.
        # CLI (interactive): createApproval already set approved/rejected synchronously.
        # Web streaming (non-interactive + on_event): block until /approvals approve|reject.
        # Unattended (non-interactive + no on_event, e.g. scheduler/non-stream /chat):
        #   fail fast - no UI to approve, blocking would deadlock the gateway.
        if not am.interactive:
            if on_event:
                on_event(ApprovalRequiredEvent(
                    approval_id=approval.approval_id,
                    tool_name=tc.tool_name,
                    arguments=tc.arguments,
                ))
                approval = am.waitForDecision(approval.approval_id)
            else:
                return ToolResult(
                    tool_call_id=tc.tool_call_id,
                    tool_name=tc.tool_name,
                    result=f"Approval required for {tc.tool_name} but no interactive UI is available (unattended mode).",
                    is_error=True,
                )

        if approval is None or approval.status != "approved":
            status = approval.status if approval else "missing"
            return ToolResult(
                tool_call_id=tc.tool_call_id,
                tool_name=tc.tool_name,
                result=f"Approval {status} for {tc.tool_name}",
                is_error=True,
            )
        result = self._tool_executor.execute(tc)
        am.markExecuted(approval.approval_id)  # no phantom 'pending' survives
        return result
