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
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, SAFETY_SHELL
from agent.approval.ApprovalManager import ApprovalManager
from agent.approval.RiskHint import riskHint
from agent.runtime.Messages import (
    BaseMessage, UserMessage, AssistantMessage,
    ToolCallMessage, ToolResultMessage,
)
from agent.runtime.ChatResponse import GeneratedImage
from typing import Any, Callable
import sys
import threading

from agent.skills.SkillUsageTracker import SkillUsageRecord, SkillUsageTracker
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent, AssistantDoneEvent, ToolCallEvent, ToolResultEvent,
    StatusEvent, ApprovalRequiredEvent, ApprovalAutoApprovedEvent, ImageEvent, RuntimeEvent,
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
        # Per-session lock: only one thread may mutate a given session at a
        # time (prevents orphaned tool calls when the user sends a new message
        # while an approval is pending, or concurrent /chat/stream requests).
        self._session_locks: dict[str, threading.Lock] = {}
        self._session_locks_guard = threading.Lock()
        # Per-session abort events: cooperative abort support.  The agent loop
        # checks this event at safe points; waitForDecision uses it instead of
        # time.sleep.  abort() sets it; _runLoop clears it on entry.
        self._session_abort_events: dict[str, threading.Event] = {}
        self._abort_events_guard = threading.Lock()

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

    def _acquireSessionLock(self, session_id: str) -> threading.Lock:
        """Obtain the per-session mutex, blocking if another thread holds it.

        Only one thread may run an agent loop for a given session at a time.
        Callers must call release() in a finally block.
        """
        with self._session_locks_guard:
            lock = self._session_locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._session_locks[session_id] = lock
        lock.acquire()
        return lock

    # ── Abort (cooperative, per-session) ───────────────────────────────────

    def abort(self, session_id: str) -> None:
        """Signal that the current run for *session_id* should abort.

        Does NOT kill threads or hold locks — it only sets a threading.Event
        that the agent loop checks at safe points.  Safe to call from any
        thread (including the web request handler).
        """
        with self._abort_events_guard:
            ev = self._session_abort_events.get(session_id)
            if ev is None:
                ev = threading.Event()
                self._session_abort_events[session_id] = ev
        ev.set()

    def _abortEvent(self, session_id: str) -> threading.Event:
        """Return the abort Event for *session_id*, creating it if needed."""
        with self._abort_events_guard:
            ev = self._session_abort_events.get(session_id)
            if ev is None:
                ev = threading.Event()
                self._session_abort_events[session_id] = ev
        return ev

    def _clearAbort(self, session_id: str) -> None:
        """Reset the abort flag at the start of a new run.

        Must be called AFTER the session lock is held, so a concurrent abort()
        only races with the current run."""
        with self._abort_events_guard:
            ev = self._session_abort_events.get(session_id)
            if ev is not None:
                ev.clear()

    def _isAborted(self, session_id: str) -> bool:
        with self._abort_events_guard:
            ev = self._session_abort_events.get(session_id)
            return ev is not None and ev.is_set()

    def _checkAbort(self, session_id: str, session, conversation, on_event,
                    batch=None, batch_idx=0):
        """If the abort flag is set, close out any remaining tools in *batch*
        starting at *batch_idx*, persist the session, emit a done event, and
        return True.  The caller should return ``"(aborted)"`` immediately."""
        if not self._isAborted(session_id):
            return False
        if batch and batch_idx < len(batch):
            for tc in batch[batch_idx:]:
                if tc.tool_name == "select_skill":
                    continue
                self._abortToolCall(tc, conversation, on_event)
        self._touchAndPersist(session, session_id)
        if on_event:
            on_event(AssistantDoneEvent(text=""))
            on_event(StatusEvent(status="Idle"))
        return True

    def _abortToolCall(self, tc: ToolCall, conversation, on_event) -> None:
        """Write an aborted tool_result for a tool that was never executed."""
        msg = "Tool execution aborted by user."
        result = ToolResult(
            tool_call_id=tc.tool_call_id, tool_name=tc.tool_name,
            result=msg, is_error=True,
        )
        conversation.addMessage(ToolResultMessage(
            tool_call_id=result.tool_call_id, tool_name=result.tool_name,
            content=result.result, result=result.result, is_error=result.is_error,
        ))
        if on_event:
            on_event(ToolResultEvent(
                tool_call_id=result.tool_call_id, tool_name=result.tool_name,
                result=result.result, is_error=result.is_error,
            ))

    # ── Public entry points (thin wrappers over the shared loop) ────────────

    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str:
        """Process a user message through the full agent loop (non-streaming).

        If skill_name is provided (explicit skill), the skill is loaded and
        injected into the context before the first LLM call.
        """
        lock = self._acquireSessionLock(session_id)
        try:
            self._clearAbort(session_id)
            session = self._prepare(session_id, user_message, skill_name)
            return self._runLoop(session, session_id, session.conversation, None)
        finally:
            lock.release()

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
        lock = self._acquireSessionLock(session_id)
        try:
            self._clearAbort(session_id)
            session = self._prepare(session_id, user_message, skill_name)
            return self._runLoop(session, session_id, session.conversation, on_event)
        finally:
            lock.release()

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
        # Bind not-yet-bound image attachments to this user turn so the model
        # sees them as native multimodal blocks (plan §4.3, §4.8). Non-image
        # attachments stay in the always-on manifest; only images bind here.
        image_ids = self._unboundImageAttachmentIds(session)
        session.conversation.addMessage(
            UserMessage(content=user_message, attachment_ids=image_ids)
        )
        self._touchAndPersist(session, session_id)
        return session

    def _unboundImageAttachmentIds(self, session) -> list[str]:
        """Image attachment ids not yet bound to any UserMessage (plan §4.3).

        Bound once to the next user turn; the binding persists via
        UserMessage.attachment_ids so it is not re-migrated on later turns.
        """
        service = self._context_builder.attachmentService()
        if service is None:
            return []
        bound: set[str] = set()
        for msg in session.conversation.getMessages():
            if isinstance(msg, UserMessage):
                bound.update(msg.attachment_ids)
        ids: list[str] = []
        for att in service.list(session.session_id):
            if att.mime_type.startswith("image/") and att.attachment_id not in bound:
                ids.append(att.attachment_id)
        return ids

    def _callLLM(self, final_messages, tool_defs, on_event):
        """Call the LLM. Returns (assistant_text, tool_calls, stop_reason).

        on_event=None -> non-streaming chat(); otherwise streams deltas.
        """
        if on_event is None:
            response = self._llm_client.chat(final_messages, tool_defs)
            return (response.assistant_message, response.tool_calls,
                    response.stop_reason, response.images)
        on_event(StatusEvent(status="Streaming"))
        text_buf: list[str] = []
        tool_calls: list[ToolCall] = []
        stop_reason: str = "end_turn"
        images: list[GeneratedImage] = []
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
            elif delta.type == "image":
                if delta.image is not None:
                    images.append(delta.image)
            elif delta.type == "done":
                stop_reason = delta.stop_reason
        return "".join(text_buf), tool_calls, stop_reason, images

    def _persistGeneratedImages(self, session_id: str, images: list[GeneratedImage], on_event) -> None:
        """Persist model-generated images as session attachments (M3)."""
        service = self._context_builder.attachmentService()
        if service is None:
            return
        for idx, img in enumerate(images, 1):
            data = img.data
            if not data:
                # URL-only images: rendered via markdown (M1); skip persistence.
                continue
            ext = (img.mime_type.split("/")[-1].split("+")[0] or "png").lower()
            filename = f"generated_{idx}.{ext}"
            try:
                att = service.createAttachment(
                    session_id=session_id, content=data, filename=filename,
                    mime_type=img.mime_type, source="model_generated",
                )
            except Exception:
                continue
            if on_event:
                on_event(ImageEvent(
                    attachment_id=att.attachment_id, filename=filename,
                    mime_type=img.mime_type,
                ))

    def _runLoop(self, session, session_id: str, conversation, on_event) -> str:
        """The single agent loop. on_event=None for run() semantics, else stream.

        README §5.8: no total iteration cap; the per-turn tool batch is capped
        (max_tool_calls_per_turn). select_skill is a meta-tool that loads skill
        context (no tool_result); all other tools execute and feed results back.

        Cooperative abort: checks _isAborted at every safe point.  When set,
        remaining tools in the batch get an aborted ToolResult, the session is
        persisted, and the loop returns ``"(aborted)"``.
        """
        per_turn_cap = self._runtime_config.max_tool_calls_per_turn
        abort_ev = self._abortEvent(session_id)
        while True:
            # ── Checkpoint 1: top of each loop iteration ──────────────────
            if self._checkAbort(session_id, session, conversation, on_event):
                return "(aborted)"

            final_messages = self._context_builder.build(session)
            self._compaction_manager.compactIfNeeded(session, final_messages)
            final_messages = self._context_builder.build(session)
            tool_defs = self._tool_registry.definitions()

            try:
                assistant_text, tool_calls, stop_reason, images = self._callLLM(final_messages, tool_defs, on_event)
            except LLMError:
                raise

            if on_event:
                on_event(AssistantDoneEvent(text=assistant_text))

            # M3: persist model-generated images as session attachments + emit events.
            if images:
                self._persistGeneratedImages(session_id, images, on_event)

            # ── Checkpoint 2: after LLM returns (stream completed or aborted) ─
            if self._checkAbort(session_id, session, conversation, on_event):
                return "(aborted)"

            truncated = (stop_reason == "max_tokens")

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
                # Persist NOW so that pending tool calls are visible on reload /
                # in the session API even while the runtime is blocked waiting
                # for approval. Prevents orphaned tool calls when the user sends
                # a new message while approval is pending (the new request sees
                # the pending call in the persisted history and serialises
                # behind the session lock).
                self._touchAndPersist(session, session_id)

                # ── Checkpoint 3: before executing any tools ───────────────
                if self._checkAbort(session_id, session, conversation, on_event,
                                    batch=batch):
                    return "(aborted)"

                # select_skill: autonomous skill use is gated by approval
                # (README §9.4) - the model deciding to load a skill is an
                # action the user must approve before the skill context loads.
                # Explicit user-invoked skills (skill_name arg on run/runStream)
                # bypass this gate, having been chosen by the user directly.
                for tc in batch:
                    if tc.tool_name == "select_skill":
                        self._gateSkillUse(session, tc, conversation, on_event, abort_ev)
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
                for idx, tc in enumerate(batch):
                    if tc.tool_name == "select_skill":
                        continue
                    # ── Checkpoint 4: before each tool ─────────────────────
                    if self._checkAbort(session_id, session, conversation, on_event,
                                        batch=batch, batch_idx=idx):
                        return "(aborted)"
                    if on_event:
                        on_event(StatusEvent(status="Calling Tool"))
                    tc.session_id = session_id  # per-call, not singleton (concurrency-safe)
                    result = self._executeWithApproval(session_id, tc, conversation, on_event, abort_ev)
                    # ── Checkpoint 5: after each tool, before next tool ────
                    if result.result == "(aborted)":
                        # _executeWithApproval returned an abort sentinel;
                        # close out the remaining tools in the batch.
                        for rem in batch[idx+1:]:
                            if rem.tool_name == "select_skill":
                                continue
                            self._abortToolCall(rem, conversation, on_event)
                        self._touchAndPersist(session, session_id)
                        if on_event:
                            on_event(StatusEvent(status="Idle"))
                        return "(aborted)"
                    if truncated and result.is_error:
                        result.result = (
                            f"Output was truncated by the token limit. "
                            f"{result.result}. "
                            f"If you were writing a large file, split it into "
                            f"smaller pieces (use edit_file to add sections "
                            f"incrementally instead of one giant create_file). "
                            f"Please continue from where you left off."
                        )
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
            else:
                conversation.addMessage(AssistantMessage(
                    content="(The model returned an empty response — it may "
                            "have hit the context or token limit. Try sending "
                            "'continue' or rephrase your request.)"
                ))
                if on_event:
                    on_event(AssistantDeltaEvent(text=conversation.getMessages()[-1].content))
                    on_event(AssistantDoneEvent(text=""))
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

    def _gateSkillUse(self, session, tc: ToolCall, conversation, on_event,
                      abort_ev: Any = None) -> None:
        """Gate autonomous skill use through approval (README §9.4).

        The model selecting a skill is an autonomous action the user must be
        told about and approve before the skill context is loaded. Phase 2:
        decide() applies mode + rules first (auto=approve, plan/deny=reject,
        allow rule on select_skill=approve); otherwise the same CLI/Web/
        unattended flow as _executeWithApproval. safety=shell so accept_edits
        does NOT auto-approve skill use (it's not a file edit). On reject,
        expiry, or unattended mode the skill is NOT loaded; a tool_result with
        the reason is appended so the model can continue without the skill.
        Explicit user-invoked skills (skill_name arg on run/runStream) bypass
        this gate, having been chosen by the user directly.
        """
        am = self._approval_manager
        approval = am.decide(
            session_id=session.session_id, tool_call_id=tc.tool_call_id,
            tool_name="select_skill", arguments=tc.arguments, safety=SAFETY_SHELL,
        )

        if approval.status == "approved" and approval.resolved_by.startswith("auto"):
            if on_event:
                on_event(ApprovalAutoApprovedEvent(
                    approval_id=approval.approval_id,
                    tool_name="select_skill", arguments=tc.arguments,
                    reason=approval.reason,
                ))
            am.markExecuted(approval.approval_id)
            self._handleSelectSkill(session, tc, conversation)
            return

        if approval.status == "rejected" and approval.resolved_by in ("plan", "deny"):
            self._skillDenied(tc, conversation, approval.reason)
            return

        if approval.status == "pending":
            if not am.interactive:
                if on_event:
                    on_event(ApprovalRequiredEvent(
                        approval_id=approval.approval_id,
                        tool_name="select_skill", arguments=tc.arguments,
                        risk_hint=riskHint("select_skill", tc.arguments),
                    ))
                    approval = am.waitForDecision(
                        approval.approval_id, cancel_event=abort_ev)
                    if approval is not None and approval.status == "pending":
                        self._skillDenied(tc, conversation, "skill use aborted by user")
                        return
                else:
                    self._skillDenied(tc, conversation, "unattended mode (no user to approve)")
                    return

        if approval is None or approval.status != "approved":
            status = approval.status if approval else "missing"
            reason = approval.reason if approval else ""
            self._skillDenied(tc, conversation, status + (f": {reason}" if reason else ""))
            return

        am.markExecuted(approval.approval_id)
        self._handleSelectSkill(session, tc, conversation)

    def _skillDenied(self, tc: ToolCall, conversation, reason: str) -> None:
        """Append a tool_result telling the model the skill was not loaded."""
        msg = f"Skill use not approved ({reason})."
        conversation.addMessage(ToolResultMessage(
            tool_call_id=tc.tool_call_id,
            tool_name="select_skill",
            content=msg,
            result=msg,
            is_error=True,
        ))

    def _executeWithApproval(self, session_id: str, tc: ToolCall, conversation,
                             on_event, abort_ev: Any = None) -> ToolResult:
        am = self._approval_manager
        tool = self._tool_registry.get(tc.tool_name)
        safety = tool.definition.safety_level if tool is not None else SAFETY_READ_ONLY
        if not am.requiresApproval(safety):
            return self._tool_executor.execute(tc)

        approval = am.decide(
            session_id=session_id, tool_call_id=tc.tool_call_id,
            tool_name=tc.tool_name, arguments=tc.arguments, safety=safety,
        )

        if approval.status == "approved" and approval.resolved_by.startswith("auto"):
            if on_event:
                on_event(ApprovalAutoApprovedEvent(
                    approval_id=approval.approval_id,
                    tool_name=tc.tool_name,
                    arguments=tc.arguments,
                    reason=approval.reason,
                ))
            result = self._tool_executor.execute(tc)
            am.markExecuted(approval.approval_id)
            return result

        if approval.status == "rejected" and approval.resolved_by in ("plan", "deny"):
            return ToolResult(
                tool_call_id=tc.tool_call_id,
                tool_name=tc.tool_name,
                result=f"Approval rejected for {tc.tool_name}: {approval.reason}",
                is_error=True,
            )

        if approval.status == "pending":
            if not am.interactive:
                if on_event:
                    hint = riskHint(tc.tool_name, tc.arguments)
                    if tool is not None:
                        extra = tool.approvalHint(tc.arguments)
                        if extra:
                            hint = f"{hint} · {extra}" if hint else extra
                    on_event(ApprovalRequiredEvent(
                        approval_id=approval.approval_id,
                        tool_name=tc.tool_name,
                        arguments=tc.arguments,
                        risk_hint=hint,
                    ))
                    approval = am.waitForDecision(
                        approval.approval_id, cancel_event=abort_ev)
                    # Abort: waitForDecision returned with status still pending;
                    # the caller will clean up remaining tools in the batch.
                    if approval is not None and approval.status == "pending":
                        return ToolResult(
                            tool_call_id=tc.tool_call_id,
                            tool_name=tc.tool_name,
                            result="(aborted)",
                            is_error=True,
                        )
                else:
                    return ToolResult(
                        tool_call_id=tc.tool_call_id,
                        tool_name=tc.tool_name,
                        result=f"Approval required for {tc.tool_name} but no interactive UI is available (unattended mode).",
                        is_error=True,
                    )

        if approval is None or approval.status != "approved":
            status = approval.status if approval else "missing"
            reason = approval.reason if approval else ""
            suffix = f": {reason}" if reason else ""
            return ToolResult(
                tool_call_id=tc.tool_call_id,
                tool_name=tc.tool_name,
                result=f"Approval {status} for {tc.tool_name}{suffix}",
                is_error=True,
            )
        result = self._tool_executor.execute(tc)
        am.markExecuted(approval.approval_id)
        return result
