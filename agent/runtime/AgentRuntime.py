from agent.sessions.Session import Session
from agent.sessions.SessionManager import SessionManager
from agent.chats.ChatManager import ChatManager
from agent.context.ContextBuilder import VISION_CONSTRAINT, ContextBuilder
from agent.context.CompactionManager import CompactionManager
from agent.context.RuntimeConfig import RuntimeConfig
from agent.providers.LLMClient import LLMClient, LLMError
from agent.providers.ModelCatalog import ModelCatalog
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.ToolExecutor import ToolExecutor
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, SAFETY_SHELL
from agent.runtime.CapabilityPolicy import CapabilityPolicy
from agent.approval.ApprovalManager import ApprovalManager
from agent.approval.RiskHint import riskHint
from agent.ask.AskManager import AskManager
from agent.runtime.Messages import (
    BaseMessage, UserMessage, AssistantMessage, SystemMessage,
    ToolCallMessage, ToolResultMessage,
)
from agent.runtime.ChatResponse import GeneratedImage
from typing import Any, Callable
import sys
import threading
from uuid import uuid4

from agent.skills.SkillUsageTracker import SkillUsageRecord, SkillUsageTracker
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent, AssistantDoneEvent, ToolCallEvent, ToolResultEvent,
    StatusEvent, ApprovalRequiredEvent, ApprovalAutoApprovedEvent, ImageEvent,
    AskUserRequiredEvent, RuntimeEvent,
)

CHAT_ALLOWED_TOOL_NAMES = frozenset({
    "read_attachment",
    "run_workflow",
    "ask_user",
    # Shuiyuan (Discourse) - workspace-free API tools, safe in Chat.
    "search_shuiyuan",
    "check_shuiyuan_replies",
    "read_shuiyuan_topic",
    "get_shuiyuan_user",
    "like_shuiyuan_post",
    "react_shuiyuan_post",
    "create_shuiyuan_topic",
    "reply_shuiyuan",
    "read_shuiyuan_posts",
    "extract_shuiyuan_images",
    # Canvas (LMS) read-only tools - workspace-free REST reads, same shape as
    # Shuiyuan. canvas_download_file is excluded: it needs a workspace to
    # sandbox the download path, so it stays Session-only.
    "canvas_list_courses",
    "canvas_list_assignments",
    "canvas_get_assignment_detail",
    "canvas_extract_assignment_links",
    "canvas_list_announcements",
    "canvas_list_quizzes",
    "canvas_get_todo",
    "canvas_list_files",
    "canvas_get_course_updates",
})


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
        ask_manager: "AskManager | None" = None,
        workspace_manager: "WorkspaceManager | None" = None,
        chat_manager: ChatManager | None = None,
        model_catalog: ModelCatalog | None = None,
    ) -> None:
        self._session_manager = session_manager
        self._chat_manager = chat_manager
        self._llm_client = llm_client
        self._model_catalog = model_catalog
        self._context_builder = context_builder
        self._compaction_manager = compaction_manager
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._runtime_config = runtime_config
        self._approval_manager = approval_manager or ApprovalManager()
        self._ask_manager = ask_manager or AskManager()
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

    def isOwnerBusy(self, owner_id: str) -> bool:
        """Return whether an owner currently has a queued/running agent loop."""
        with self._session_locks_guard:
            lock = self._session_locks.get(owner_id)
            return bool(lock and lock.locked())

    def _touchAndPersist(self, session: Any, session_id: str, manager: Any = None) -> None:
        """Mark a conversation updated and persist it."""
        session.touch()
        owner_manager = manager or self._session_manager
        if not owner_manager.save(session_id):
            # save() swallows SessionStoreError -> False; surface it so a
            # persistence failure isn't silent (history may not survive restart).
            print(f"Warning: failed to persist conversation {session_id[:8]}... "
                  f"(history may not survive restart)", file=sys.stderr)

    def _acquireSessionLock(
        self,
        session_id: str,
        on_queued: Callable[[], None] | None = None,
        on_acquired: Callable[[], None] | None = None,
    ) -> threading.Lock:
        """Obtain the per-session mutex, blocking if another thread holds it.

        Only one thread may run an agent loop for a given session at a time.
        Callers must call release() in a finally block.
        """
        with self._session_locks_guard:
            lock = self._session_locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._session_locks[session_id] = lock
        if lock.locked() and on_queued:
            on_queued()
        lock.acquire()
        if on_acquired:
            on_acquired()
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
                    batch=None, batch_idx=0, manager: Any = None,
                    allow_skills: bool = True):
        """If the abort flag is set, close out any remaining tools in *batch*
        starting at *batch_idx*, persist the session, emit a done event, and
        return True.  The caller should return ``"(aborted)"`` immediately."""
        if not self._isAborted(session_id):
            return False
        if batch and batch_idx < len(batch):
            for tc in batch[batch_idx:]:
                if allow_skills and tc.toolName == "select_skill":
                    continue
                self._abortToolCall(tc, conversation, on_event)
        self._touchAndPersist(session, session_id, manager)
        if on_event:
            on_event(AssistantDoneEvent(text=""))
            on_event(StatusEvent(status="Idle"))
        return True

    def _abortToolCall(self, tc: ToolCall, conversation, on_event) -> None:
        """Write an aborted tool_result for a tool that was never executed."""
        msg = "Tool execution aborted by user."
        result = ToolResult(
            tool_call_id=tc.toolCallId, tool_name=tc.toolName,
            result=msg, is_error=True,
        )
        conversation.addMessage(ToolResultMessage(
            tool_call_id=result.toolCallId, tool_name=result.toolName,
            content=result.result, result=result.result, is_error=result.isError,
        ))
        if on_event:
            on_event(ToolResultEvent(
                tool_call_id=result.toolCallId, tool_name=result.toolName,
                result=result.result, is_error=result.isError,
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

    def runUnattendedStream(
        self,
        session_id: str,
        user_message: str,
        on_queued: Callable[[], None] | None = None,
        on_started: Callable[[], None] | None = None,
    ) -> str:
        """Run a Session task with streaming LLM transport but unattended approvals.

        Scheduler jobs have no live UI, so write/shell approvals must keep the
        run() fail-fast behavior. The only thing this changes is the LLM
        transport: Anthropic-compatible clients require streaming for long
        requests.
        """
        lock = self._acquireSessionLock(
            session_id,
            on_queued=on_queued,
            on_acquired=on_started,
        )
        try:
            self._clearAbort(session_id)
            session = self._prepare(session_id, user_message, None)
            return self._runLoop(
                session,
                session_id,
                session.conversation,
                None,
                force_stream_llm=True,
            )
        finally:
            lock.release()

    def runChat(self, chat_id: str, user_message: str) -> str:
        """Run one workspace-free Chat turn."""
        lock = self._acquireSessionLock(chat_id)
        try:
            self._clearAbort(chat_id)
            chat = self._prepareChat(chat_id, user_message)
            return self._runLoop(
                chat,
                chat_id,
                chat.conversation,
                None,
                manager=self._chat_manager,
                allowed_tool_names=CHAT_ALLOWED_TOOL_NAMES,
                allow_skills=False,
            )
        finally:
            lock.release()

    def runChatUnattendedStream(
        self,
        chat_id: str,
        user_message: str,
        on_queued: Callable[[], None] | None = None,
        on_started: Callable[[], None] | None = None,
    ) -> str:
        """Run a Chat task with streaming LLM transport and Chat boundaries."""
        lock = self._acquireSessionLock(
            chat_id,
            on_queued=on_queued,
            on_acquired=on_started,
        )
        try:
            self._clearAbort(chat_id)
            chat = self._prepareChat(chat_id, user_message)
            return self._runLoop(
                chat,
                chat_id,
                chat.conversation,
                None,
                manager=self._chat_manager,
                allowed_tool_names=CHAT_ALLOWED_TOOL_NAMES,
                allow_skills=False,
                force_stream_llm=True,
            )
        finally:
            lock.release()

    def runChatStream(
        self,
        chat_id: str,
        user_message: str,
        on_event: Callable[[RuntimeEvent], None],
    ) -> str:
        """Streaming variant for workspace-free Chats."""
        lock = self._acquireSessionLock(chat_id)
        try:
            self._clearAbort(chat_id)
            chat = self._prepareChat(chat_id, user_message)
            return self._runLoop(
                chat,
                chat_id,
                chat.conversation,
                on_event,
                manager=self._chat_manager,
                allowed_tool_names=CHAT_ALLOWED_TOOL_NAMES,
                allow_skills=False,
            )
        finally:
            lock.release()

    def compactOwner(self, owner_id: str, context_type: str = "session") -> dict:
        """Manually compact a Session or Chat under the shared owner mutex."""
        if context_type not in {"session", "chat"}:
            raise LLMError(f"Unsupported context type: {context_type}")
        manager = self._chat_manager if context_type == "chat" else self._session_manager
        if manager is None:
            raise LLMError(f"{context_type.title()} manager is not configured")

        lock = self._acquireSessionLock(owner_id)
        try:
            owner = manager.loadOrGet(owner_id)
            if owner is None:
                raise LLMError(f"{context_type.title()} not found: {owner_id}")
            allow_skills = context_type == "session"
            context = self._context_builder.build(
                owner, include_skills=allow_skills
            )
            definitions = self._toolDefinitions(
                CHAT_ALLOWED_TOOL_NAMES if context_type == "chat" else None,
                context_type=context_type,
            )
            if self._model_catalog is not None:
                if owner.modelSelection is None:
                    owner.modelSelection = self._model_catalog.defaultSelection
                with self._model_catalog.activate(owner.modelSelection):
                    result = self._compaction_manager.compactNow(
                        owner, context, definitions
                    )
            else:
                result = self._compaction_manager.compactNow(
                    owner, context, definitions
                )
            if result["compacted"] > 0:
                self._touchAndPersist(owner, owner_id, manager)
            return result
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
        if self._workspace_manager is not None and session.workspacePath:
            self._workspace_manager.ensureBound(session.sessionId, session.workspacePath)

        # Explicit skill: load immediately + record usage (README §9.4).
        # Auto-selected skills (via the select_skill tool) are recorded in
        # _handleSelectSkill.
        if skill_name and self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                session.selectedSkill = skill_name
                self._usage_tracker.record(SkillUsageRecord(
                    skill_name=skill_name, session_id=session_id,
                    source="explicit", user_task=user_message,
                ), session=session)

        self._appendUserMessage(session, session_id, user_message)
        self._touchAndPersist(session, session_id)
        return session

    def _prepareChat(self, chat_id: str, user_message: str):
        """Load a Chat without workspace binding or skill state."""
        if self._chat_manager is None:
            raise LLMError("Chat manager is not configured")
        chat = self._chat_manager.loadOrGet(chat_id)
        if chat is None:
            raise LLMError(f"Chat not found: {chat_id}")
        self._appendUserMessage(chat, chat_id, user_message)
        self._touchAndPersist(chat, chat_id, self._chat_manager)
        return chat

    def _appendUserMessage(self, session: Any, session_id: str, user_message: str) -> None:
        """Present new attachments and append the user turn."""
        # Present any not-yet-presented attachments BEFORE the user's message, so
        # the attachment presentation precedes the question chronologically
        # (ContextBuilder.presentNewAttachments is once-only, persisted on the
        # session). Done here (shared by run/runStream) so both paths see it.
        self._context_builder.presentNewAttachments(session)
        # Bind not-yet-bound image attachments to this user turn so the model
        # sees them as native multimodal blocks (plan §4.3, §4.8). Non-image
        # attachments stay in the always-on manifest; only images bind here.
        image_ids = self._unboundImageAttachmentIds(session)
        skip = (
            image_ids
            if image_ids and not self._visionSupportedFor(session)
            else []
        )
        if skip:
            # Non-vision model: do not add new images to the outgoing request.
            # Historical images already bound to earlier turns stay bound and
            # keep flowing (the provider may error on them; that is allowed).
            # Report the skip to the model as a synthetic tool_result error so
            # it is uniform with rejected image-adding tool calls.
            image_ids = []
        session.conversation.addMessage(
            UserMessage(content=user_message, attachment_ids=image_ids)
        )
        if skip:
            notice = (
                f"{len(skip)} 张图片附件因当前模型不支持视觉输入,"
                f"未包含在本次请求中。如需查看图片,请切换到支持多模态的模型。"
            )
            # Synthesize a tool_use + tool_result pair so the model receives
            # the error in the same tool-result form as a rejected tool call
            # (adapters require tool_use/tool_result to be paired).
            call_id = f"att-skip-{uuid4().hex[:12]}"
            session.conversation.addMessage(ToolCallMessage(
                content="",
                tool_call_id=call_id,
                tool_name="upload_attachment",
                arguments={},
            ))
            session.conversation.addMessage(ToolResultMessage(
                tool_call_id=call_id,
                tool_name="upload_attachment",
                content=notice,
                result=notice,
                is_error=True,
            ))

    def _unboundImageAttachmentIds(self, session) -> list[str]:
        """Image attachment ids not yet bound to any UserMessage (plan §4.3).

        Bound once to the next user turn; the binding persists via
        UserMessage.attachmentIds so it is not re-migrated on later turns.
        """
        service = self._context_builder.attachmentService()
        if service is None:
            return []
        bound: set[str] = set()
        for msg in session.conversation.getMessages():
            if isinstance(msg, UserMessage):
                bound.update(msg.attachmentIds)
        ids: list[str] = []
        for att in service.list(session.sessionId):
            if att.mime_type.startswith("image/") and att.attachment_id not in bound:
                ids.append(att.attachment_id)
        return ids

    def _visionSupportedFor(self, session) -> bool:
        """Whether the session's effective model declares vision support.

        Resolved from the live model catalog — the same ``capabilities.vision``
        flag the Settings dialog's Vision checkbox edits (app/webgui/app.jsx),
        persisted via PUT /config/models. The selection here matches the one
        _runLoop will activate (session.modelSelection, else catalog default),
        so the gate agrees with the model that actually runs. No catalog
        (legacy client path) or a resolve failure -> be permissive.
        """
        if self._model_catalog is None:
            return True
        selection = (
            session.modelSelection
            if session.modelSelection is not None
            else self._model_catalog.defaultSelection
        )
        try:
            return self._model_catalog.resolve(selection).config.capabilities.vision
        except Exception:
            return True

    def _visionSupported(self) -> bool:
        """Whether the currently-bound model (inside activate()) supports vision.

        Mirrors the tools-capability gate; used mid-loop where the catalog's
        ContextVar is bound to the running model.
        """
        if self._model_catalog is None:
            return True
        try:
            return self._model_catalog.currentContext().config.capabilities.vision
        except Exception:
            return True

    def _callLLM(
        self,
        final_messages,
        tool_defs,
        on_event,
        force_stream: bool = False,
        abort_ev: Any = None,
    ):
        """Call the LLM. Returns (assistant_text, tool_calls, stop_reason).

        on_event=None -> non-streaming chat(), unless force_stream=True for
        unattended scheduler runs that still need streaming transport.

        ``abort_ev``: cooperative abort during streaming. The in-flight LLM
        response is the one spot the loop cannot reach a checkpoint, so an
        abort would otherwise leave the run (and its session lock /
        ``isOwnerBusy``) busy until the provider finishes. Checking it between
        deltas breaks out early (closing the generator releases the HTTP
        stream); the caller's checkpoint then persists and returns "(aborted)".
        """
        if on_event is None and not force_stream:
            response = self._llm_client.chat(final_messages, tool_defs)
            return (response.assistant_message, response.tool_calls,
                    response.stop_reason, response.images)
        if on_event:
            on_event(StatusEvent(status="Streaming"))
        text_buf: list[str] = []
        tool_calls: list[ToolCall] = []
        stop_reason: str = "end_turn"
        images: list[GeneratedImage] = []
        for delta in self._llm_client.chatStream(final_messages, tool_defs):
            if abort_ev is not None and abort_ev.is_set():
                break
            if delta.type == "text":
                text_buf.append(delta.text)
                if on_event:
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

    def _runLoop(
        self,
        session,
        session_id: str,
        conversation,
        on_event,
        manager: Any = None,
        allowed_tool_names: frozenset[str] | None = None,
        allow_skills: bool = True,
        force_stream_llm: bool = False,
    ) -> str:
        """Bind one immutable model snapshot, then execute the agent loop."""
        try:
            if self._model_catalog is None:
                return self._runLoopBound(
                    session, session_id, conversation, on_event,
                    manager=manager,
                    allowed_tool_names=allowed_tool_names,
                    allow_skills=allow_skills,
                    force_stream_llm=force_stream_llm,
                )
            if session.modelSelection is None:
                session.modelSelection = self._model_catalog.defaultSelection
                self._touchAndPersist(session, session_id, manager)
            with self._model_catalog.activate(session.modelSelection):
                return self._runLoopBound(
                    session, session_id, conversation, on_event,
                    manager=manager,
                    allowed_tool_names=allowed_tool_names,
                    allow_skills=allow_skills,
                    force_stream_llm=force_stream_llm,
                )
        except Exception:
            # The user turn is persisted by _prepare() before the LLM call. If
            # the run then fails, persist a matching assistant-side terminal
            # message as well. Otherwise the Web UI briefly shows its SSE error
            # and immediately loses it when it refreshes from disk, leaving an
            # apparently missing final turn after reload.
            self._recordRunFailure(session, session_id, conversation, manager)
            raise

    def _recordRunFailure(
        self,
        session: Any,
        session_id: str,
        conversation: Any,
        manager: Any = None,
    ) -> None:
        """Persist a safe, durable terminal message for a failed agent run."""
        message = (
            "Generation failed before a response was completed. "
            "Your message was preserved; please retry."
        )
        try:
            conversation.addMessage(AssistantMessage(content=message))
            self._touchAndPersist(session, session_id, manager)
        except Exception as persist_error:
            # Never hide the original provider/runtime exception behind a
            # secondary persistence failure.
            print(
                f"Warning: failed to persist run failure for {session_id[:8]}...: "
                f"{persist_error}",
                file=sys.stderr,
            )

    def _runLoopBound(
        self,
        session,
        session_id: str,
        conversation,
        on_event,
        manager: Any = None,
        allowed_tool_names: frozenset[str] | None = None,
        allow_skills: bool = True,
        force_stream_llm: bool = False,
    ) -> str:
        """The single agent loop. on_event=None for run() semantics, else stream.

        README §5.8: no total iteration cap; the per-turn tool batch is capped
        (max_tool_calls_per_turn). select_skill is a meta-tool that loads skill
        context (no tool_result); all other tools execute and feed results back.

        Cooperative abort: checks _isAborted at every safe point.  When set,
        remaining tools in the batch get an aborted ToolResult, the session is
        persisted, and the loop returns ``"(aborted)"``.
        """
        per_turn_cap = self._runtime_config.maxToolCallsPerTurn
        abort_ev = self._abortEvent(session_id)
        while True:
            # ── Checkpoint 1: top of each loop iteration ──────────────────
            if self._checkAbort(
                session_id, session, conversation, on_event, manager=manager,
                allow_skills=allow_skills,
            ):
                return "(aborted)"

            context_type = "chat" if manager is self._chat_manager else "session"
            tool_defs = self._toolDefinitions(
                allowed_tool_names,
                context_type=context_type,
            )
            if (
                self._model_catalog is not None
                and not self._model_catalog.currentContext().config.capabilities.tools
            ):
                tool_defs = []
            final_messages = (
                self._context_builder.build(session)
                if allow_skills
                else self._context_builder.build(session, include_skills=False)
            )
            compacted_before = session.compactedUpTo
            self._compaction_manager.compactIfNeeded(
                session, final_messages, tool_defs
            )
            if session.compactedUpTo != compacted_before:
                # Compaction is a state mutation and must survive an ensuing
                # LLM/tool failure. Persist it immediately before continuing.
                self._touchAndPersist(session, session_id, manager)
                if on_event:
                    summary = session.summary.content if session.summary else ""
                    preview = summary[:160] + ("..." if len(summary) > 160 else "")
                    on_event(StatusEvent(
                        status=f"Compacted {session.compactedUpTo - compacted_before} messages"
                        + (f": {preview}" if preview else "")
                    ))
            final_messages = (
                self._context_builder.build(session)
                if allow_skills
                else self._context_builder.build(session, include_skills=False)
            )
            bound_tool_results = getattr(
                self._context_builder, "boundToolResults", None
            )
            if callable(bound_tool_results):
                final_messages = bound_tool_results(final_messages)

            if not self._visionSupported():
                # Non-vision models get a brief constraint at the very front of
                # the system context, ahead of the user-editable system prompt.
                # Handled in the agent layer (runtime), not in system_prompt.md.
                final_messages.insert(0, SystemMessage(content=VISION_CONSTRAINT))

            try:
                assistant_text, tool_calls, stop_reason, images = self._callLLM(
                    final_messages,
                    tool_defs,
                    on_event,
                    force_stream=force_stream_llm,
                    abort_ev=abort_ev,
                )
            except LLMError:
                raise

            if on_event:
                on_event(AssistantDoneEvent(text=assistant_text))

            # M3: persist model-generated images as session attachments + emit events.
            if images:
                if self._visionSupported():
                    self._persistGeneratedImages(session_id, images, on_event)
                else:
                    # Non-vision model: drop generated images so it cannot add
                    # new ones to the conversation. Feed the model an error
                    # notice inside its own turn text — visible to the user and
                    # to the model on the next round (no extra LLM call, and no
                    # extra user message that could break Anthropic role
                    # alternation).
                    assistant_text += (
                        f"\n\n[模型返回了 {len(images)} 张图片,但当前模型不支持图像输出,"
                        f"已丢弃,不会保存到对话中。]"
                    )

            # ── Checkpoint 2: after LLM returns (stream completed or aborted) ─
            if self._checkAbort(
                session_id, session, conversation, on_event, manager=manager,
                allow_skills=allow_skills,
            ):
                return "(aborted)"

            truncated = (stop_reason == "max_tokens")

            if tool_calls:
                # README §5.8: cap the per-turn tool batch (default 5).
                batch = tool_calls[:per_turn_cap]
                for tc in batch:
                    conversation.addMessage(ToolCallMessage(
                        content=assistant_text,
                        tool_call_id=tc.toolCallId,
                        tool_name=tc.toolName,
                        arguments=tc.arguments,
                    ))
                # Persist NOW so that pending tool calls are visible on reload /
                # in the session API even while the runtime is blocked waiting
                # for approval. Prevents orphaned tool calls when the user sends
                # a new message while approval is pending (the new request sees
                # the pending call in the persisted history and serialises
                # behind the session lock).
                self._touchAndPersist(session, session_id, manager)

                # ── Checkpoint 3: before executing any tools ───────────────
                if self._checkAbort(session_id, session, conversation, on_event,
                                    batch=batch, manager=manager,
                                    allow_skills=allow_skills):
                    return "(aborted)"

                # select_skill: autonomous skill use is gated by approval
                # (README §9.4) - the model deciding to load a skill is an
                # action the user must approve before the skill context loads.
                # Explicit user-invoked skills (skill_name arg on run/runStream)
                # bypass this gate, having been chosen by the user directly.
                for tc in batch:
                    if allow_skills and tc.toolName == "select_skill":
                        self._gateSkillUse(
                            session, tc, conversation, on_event, abort_ev,
                            permission_mode=session.approvalMode,
                        )
                # Emit tool-call events to the stream (skip select_skill)
                if on_event:
                    for tc in batch:
                        if not (allow_skills and tc.toolName == "select_skill"):
                            on_event(ToolCallEvent(
                                tool_call_id=tc.toolCallId,
                                tool_name=tc.toolName,
                                arguments=tc.arguments,
                            ))
                # Execute non-select_skill tools (skip select_skill)
                for idx, tc in enumerate(batch):
                    if allow_skills and tc.toolName == "select_skill":
                        continue
                    # ── Checkpoint 4: before each tool ─────────────────────
                    if self._checkAbort(session_id, session, conversation, on_event,
                                        batch=batch, batch_idx=idx, manager=manager,
                                        allow_skills=allow_skills):
                        return "(aborted)"
                    if on_event:
                        on_event(StatusEvent(status="Calling Tool"))
                    tc.sessionId = session_id  # per-call, not singleton (concurrency-safe)
                    result = self._executeWithApproval(
                        session_id,
                        tc,
                        conversation,
                        on_event,
                        abort_ev,
                        allowed_tool_names=allowed_tool_names,
                        permission_mode=session.approvalMode,
                    )
                    # ── Checkpoint 5: after each tool, before next tool ────
                    if result.result == "(aborted)":
                        # _executeWithApproval returned an abort sentinel;
                        # close out the remaining tools in the batch.
                        for rem in batch[idx+1:]:
                            if allow_skills and rem.toolName == "select_skill":
                                continue
                            self._abortToolCall(rem, conversation, on_event)
                        self._touchAndPersist(session, session_id, manager)
                        if on_event:
                            on_event(StatusEvent(status="Idle"))
                        return "(aborted)"
                    if truncated and result.isError:
                        result.result = (
                            f"Output was truncated by the token limit. "
                            f"{result.result}. "
                            f"If you were writing a large file, split it into "
                            f"smaller pieces (use edit_file to add sections "
                            f"incrementally instead of one giant create_file). "
                            f"Please continue from where you left off."
                        )
                    conversation.addMessage(ToolResultMessage(
                        tool_call_id=result.toolCallId,
                        tool_name=result.toolName,
                        content=result.result,
                        result=result.result,
                        is_error=result.isError,
                    ))
                    if on_event:
                        on_event(ToolResultEvent(
                            tool_call_id=result.toolCallId,
                            tool_name=result.toolName,
                            result=result.result,
                            is_error=result.isError,
                        ))
                self._touchAndPersist(session, session_id, manager)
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
            self._touchAndPersist(session, session_id, manager)
            if allow_skills:
                session.selectedSkill = None  # Clear skill for next turn
            if on_event:
                on_event(StatusEvent(status="Idle"))
            return assistant_text

    def _toolDefinitions(
        self,
        allowed_tool_names: frozenset[str] | None = None,
        *,
        context_type: str = "session",
        capabilities: frozenset[str] | None = None,
    ) -> list:
        definitions = self._tool_registry.definitions()
        return CapabilityPolicy(
            context_type=context_type,
            capabilities=capabilities or frozenset(),
            allowed_tool_names=allowed_tool_names,
        ).filter(definitions)

    def _handleSelectSkill(self, session, tc: ToolCall, conversation) -> None:
        """Handle select_skill tool call: load skill context, record usage."""
        skill_name = tc.arguments.get("skill_name", "")
        reason = tc.arguments.get("reason", "")

        # Record usage
        self._usage_tracker.record(SkillUsageRecord(
            skill_name=skill_name,
            session_id=session.sessionId,
            source="auto",
            user_task="",
            reason=reason,
        ), session=session)

        # Set skill in context builder + ALWAYS append a tool_result (every
        # tool_call must have a matching tool_result before the next LLM turn,
        # else OpenAI/Anthropic reject the request).
        if self._skill_registry:
            skill = self._skill_registry.get(skill_name)
            if skill:
                session.selectedSkill = skill_name
                msg = f"Skill '{skill_name}' loaded" + (f": {reason}" if reason else "") + "."
                conversation.addMessage(
                    ToolResultMessage(
                        tool_call_id=tc.toolCallId,
                        tool_name="select_skill",
                        content=msg,
                        result=msg,
                        is_error=False,
                    )
                )
            else:
                conversation.addMessage(
                    ToolResultMessage(
                        tool_call_id=tc.toolCallId,
                        tool_name="select_skill",
                        content=f"Skill not found: {skill_name}",
                        result=f"Skill not found: {skill_name}",
                        is_error=True,
                    )
                )

    def _gateSkillUse(self, session, tc: ToolCall, conversation, on_event,
                      abort_ev: Any = None,
                      permission_mode: str | None = None) -> None:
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
            session_id=session.sessionId, tool_call_id=tc.toolCallId,
            tool_name="select_skill", arguments=tc.arguments, safety=SAFETY_SHELL,
            permission_mode=permission_mode,
        )

        if approval.status == "approved" and approval.resolvedBy.startswith("auto"):
            if on_event:
                on_event(ApprovalAutoApprovedEvent(
                    approval_id=approval.approvalId,
                    tool_name="select_skill", arguments=tc.arguments,
                    reason=approval.reason,
                ))
            am.markExecuted(approval.approvalId)
            self._handleSelectSkill(session, tc, conversation)
            return

        if approval.status == "rejected" and approval.resolvedBy in ("plan", "deny"):
            self._skillDenied(tc, conversation, approval.reason)
            return

        if approval.status == "pending":
            if not am.interactive:
                if on_event:
                    on_event(ApprovalRequiredEvent(
                        approval_id=approval.approvalId,
                        tool_name="select_skill", arguments=tc.arguments,
                        risk_hint=riskHint("select_skill", tc.arguments),
                    ))
                    approval = am.waitForDecision(
                        approval.approvalId, cancel_event=abort_ev)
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

        am.markExecuted(approval.approvalId)
        self._handleSelectSkill(session, tc, conversation)

    def _skillDenied(self, tc: ToolCall, conversation, reason: str) -> None:
        """Append a tool_result telling the model the skill was not loaded."""
        msg = f"Skill use not approved ({reason})."
        conversation.addMessage(ToolResultMessage(
            tool_call_id=tc.toolCallId,
            tool_name="select_skill",
            content=msg,
            result=msg,
            is_error=True,
        ))

    def _executeAskUser(
        self,
        session_id: str,
        tc: ToolCall,
        on_event,
        abort_ev: Any = None,
    ) -> ToolResult:
        """Handle the ask_user tool: suspend the run until the user answers.

        In CLI mode AskManager.createAsk prompts synchronously and returns an
        answered request; in Gateway mode the request stays pending, we emit an
        ``ask_user`` SSE event, and block in waitForAnswer (a cooperative poll
        of the file store) until the user answers via /asks/{id}/answer. The
        answer returns as this tool's result and re-enters the conversation as a
        normal tool_result.
        """
        arguments = tc.arguments or {}
        question = str(arguments.get("question") or "").strip()
        options = arguments.get("options") or []
        if isinstance(options, str):
            options = [options]
        if not isinstance(options, list):
            options = []
        allow_chat = bool(arguments.get("allow_chat", True))
        if not question:
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result="ask_user requires a non-empty question.",
                is_error=True,
            )
        try:
            ask = self._ask_manager.createAsk(
                session_id, tc.toolCallId, question,
                options=[str(option) for option in options],
                allow_chat=allow_chat,
            )
        except ValueError as exc:
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=str(exc),
                is_error=True,
            )

        if ask.status == "answered":
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=ask.answer,
            )
        if ask.status == "aborted":
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result="(aborted)",
                is_error=True,
            )

        # Gateway mode: notify the UI and block until the user answers.
        if on_event:
            on_event(AskUserRequiredEvent(
                ask_id=ask.askId,
                tool_call_id=tc.toolCallId,
                question=ask.question,
                options=ask.options,
                allow_chat=ask.allowChat,
            ))
            ask = self._ask_manager.waitForAnswer(ask.askId, cancel_event=abort_ev)
            if ask is None:
                return ToolResult(
                    tool_call_id=tc.toolCallId,
                    tool_name=tc.toolName,
                    result="(aborted)",
                    is_error=True,
                )
            if ask.status == "answered":
                return ToolResult(
                    tool_call_id=tc.toolCallId,
                    tool_name=tc.toolName,
                    result=ask.answer,
                )
            if ask.status == "expired":
                return ToolResult(
                    tool_call_id=tc.toolCallId,
                    tool_name=tc.toolName,
                    result="(expired - no answer within the timeout)",
                    is_error=True,
                )
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result="(aborted)",
                is_error=True,
            )
        return ToolResult(
            tool_call_id=tc.toolCallId,
            tool_name=tc.toolName,
            result="ask_user requires an interactive UI but none is available (unattended mode).",
            is_error=True,
        )

    def _executeWithApproval(
        self,
        session_id: str,
        tc: ToolCall,
        conversation,
        on_event,
        abort_ev: Any = None,
        allowed_tool_names: frozenset[str] | None = None,
        permission_mode: str | None = None,
    ) -> ToolResult:
        if allowed_tool_names is not None and tc.toolName not in allowed_tool_names:
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=f"Tool '{tc.toolName}' is not available in Chat.",
                is_error=True,
            )
        if tc.toolName == "ask_user":
            return self._executeAskUser(session_id, tc, on_event, abort_ev)
        am = self._approval_manager
        tool = self._tool_registry.get(tc.toolName)
        if (
            not self._visionSupported()
            and tool is not None
            and tool.definition.addsImages
        ):
            # Non-vision models must not add images into the conversation via
            # tools (e.g. extract_shuiyuan_images). Reject before execution so
            # no attachment is created; the error feeds back to the model on
            # the next round.
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=(
                    "当前模型不支持视觉输入,无法通过该工具把图片加入对话。"
                    "如需添加图片,请切换到支持多模态的模型。"
                ),
                is_error=True,
            )
        safety = tool.definition.safetyLevel if tool is not None else SAFETY_READ_ONLY
        if not am.requiresApproval(safety):
            return self._tool_executor.execute(tc)

        approval = am.decide(
            session_id=session_id, tool_call_id=tc.toolCallId,
            tool_name=tc.toolName, arguments=tc.arguments, safety=safety,
            permission_mode=permission_mode,
            require_confirm=tool.definition.requireConfirm if tool is not None else False,
        )

        if approval.status == "approved" and approval.resolvedBy.startswith("auto"):
            if on_event:
                on_event(ApprovalAutoApprovedEvent(
                    approval_id=approval.approvalId,
                    tool_name=tc.toolName,
                    arguments=tc.arguments,
                    reason=approval.reason,
                ))
            result = self._tool_executor.execute(tc)
            am.markExecuted(approval.approvalId)
            return result

        if approval.status == "rejected" and approval.resolvedBy in ("plan", "deny"):
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=f"Approval rejected for {tc.toolName}: {approval.reason}",
                is_error=True,
            )

        if approval.status == "pending":
            if not am.interactive:
                if on_event:
                    hint = riskHint(tc.toolName, tc.arguments)
                    if tool is not None:
                        extra = tool.approvalHint(tc.arguments)
                        if extra:
                            hint = f"{hint} · {extra}" if hint else extra
                    on_event(ApprovalRequiredEvent(
                        approval_id=approval.approvalId,
                        tool_name=tc.toolName,
                        arguments=tc.arguments,
                        risk_hint=hint,
                    ))
                    approval = am.waitForDecision(
                        approval.approvalId, cancel_event=abort_ev)
                    # Abort: waitForDecision returned with status still pending;
                    # the caller will clean up remaining tools in the batch.
                    if approval is not None and approval.status == "pending":
                        return ToolResult(
                            tool_call_id=tc.toolCallId,
                            tool_name=tc.toolName,
                            result="(aborted)",
                            is_error=True,
                        )
                else:
                    return ToolResult(
                        tool_call_id=tc.toolCallId,
                        tool_name=tc.toolName,
                        result=f"Approval required for {tc.toolName} but no interactive UI is available (unattended mode).",
                        is_error=True,
                    )

        if approval is None or approval.status != "approved":
            status = approval.status if approval else "missing"
            reason = approval.reason if approval else ""
            suffix = f": {reason}" if reason else ""
            return ToolResult(
                tool_call_id=tc.toolCallId,
                tool_name=tc.toolName,
                result=f"Approval {status} for {tc.toolName}{suffix}",
                is_error=True,
            )
        result = self._tool_executor.execute(tc)
        am.markExecuted(approval.approvalId)
        return result
