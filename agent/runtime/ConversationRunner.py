from __future__ import annotations
from agent.runtime.RuntimeCapability import RuntimeCapability
from agent.runtime.ToolProfiles import buildHarnessToolsets, harnessProfile
from agent.providers.AuxiliaryUsage import auxiliaryUsage, auxiliaryCancellation
from dataclasses import asdict
from agent.runtime.ToolResultPolicy import serialize
from agent.shell.CommandExecutor import CommandExecutor
from agent.workflows.Workflow import WorkflowSpec
from agent.UserMessages import LocalizedText, errorDescriptor, messageDescriptor

import asyncio
import threading
from contextlib import nullcontext
import anyio
from pathlib import Path
from typing import Any, Callable
import uuid
import time
from datetime import datetime, timezone

from pydantic_ai import (
    capture_run_messages,
    Agent,
    AgentRunResultEvent,
    DeferredToolRequests,
    DeferredToolResults,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    RetryPromptPart,
    RunCancelled,
    TextPartDelta,
    BinaryContent,
    TextContent,
    ToolDenied,
    UsageLimits,
)
from pydantic_ai.usage import RunUsage
from pydantic_ai.capabilities import ToolSearch

from agent.conversations.Conversation import ConversationRecord, OwnerKey
from agent.conversations.ConversationRepository import (
    ConversationConflictError,
)
from agent.conversations.HistoryCodec import userPromptTextAndIds
from pydantic_ai.messages import ModelRequest, ModelResponse, SystemPromptPart, UserPromptPart, TextPart
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.approval.RiskHint import riskHint
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.PydanticModelFactory import buildPydanticModel, closePydanticModel
from agent.runtime.RunRegistry import RunRegistry, ActiveRun
from agent.runtime.RunPolicy import RunPolicy
from agent.runtime.IntegrationClients import IntegrationClients
from agent.runtime.StreamEvents import (
    RunActivityEvent,
    AssistantDeltaEvent,
    AssistantDoneEvent,
    AskUserRequiredEvent,
    ApprovalExpiredEvent,
    ApprovalRequiredEvent,
    ImageEvent,
    StatusEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent.runtime.RunDeps import PydanticRunDeps
from agent.attachments.Attachment import imageRefsFromToolMetadata


class PydanticConversationRunner:
    """The single native-history conversation execution boundary."""

    def __init__(
        self,
        *,
        context_builder: Any,
        extra_toolsets: list[Any] | None = None,
        model_catalog: ModelCatalog | None = None,
        run_registry: RunRegistry | None = None,
        model_resolver: Callable[[Any], Any] | None = None,
        permission_policy: PermissionPolicy | None = None,
        interaction_broker: InteractionBroker | None = None,
        repository: Any,
        workspace_manager: Any = None,
        command_executor: CommandExecutor | None = None,
        attachment_service: Any = None,
        download_registry: Any = None,
        mcp_toolsets: list[Any] | None = None,
        skill_registry: Any = None,
        workflow_registry: Any = None,
        workflow_run_store: Any = None,
        canvas_client: Any = None,
        auxiliary_llm: Any = None,
        shuiyuan_client: Any = None,
        jcourse_client: Any = None,
        jwxt_client: Any = None,
        icourse_client: Any = None,
        mysjtu_browser: Any = None,
        web_search_client: Any = None,
        comfyui_client: Any = None,
        runtime_config: Any = None,
        compaction_manager: Any = None,
    ) -> None:
        self._context_builder = context_builder
        self._extra_toolsets = list(extra_toolsets or [])
        self._catalog = model_catalog
        self._runs = run_registry or RunRegistry(getattr(runtime_config, "maxConcurrentRuns", 16))
        self._model_resolver = model_resolver
        self._permission_policy = permission_policy
        self._interaction_broker = interaction_broker
        self._repository = repository
        self._workspace_manager = workspace_manager
        self._command_executor = command_executor
        self._attachment_service = attachment_service
        self._download_registry = download_registry
        self._mcp_toolsets = list(mcp_toolsets or [])
        self._skill_registry = skill_registry
        self._workflow_registry = workflow_registry
        self._workflow_run_store = workflow_run_store
        self._canvas_client = canvas_client
        self._auxiliary_llm = auxiliary_llm
        self._integration_lock = threading.RLock()
        self._shuiyuan_client = shuiyuan_client
        self._web_search_client = web_search_client
        self._comfyui_client = comfyui_client
        self._clients = IntegrationClients(shuiyuan_client=shuiyuan_client,
            jcourse_client=jcourse_client, jwxt_client=jwxt_client, icourse_client=icourse_client,
            mysjtu_browser=mysjtu_browser,
            workflow_registry=workflow_registry.snapshot() if workflow_registry is not None else None)
        self._runtime_config = runtime_config
        self._compaction_manager = compaction_manager
        self._agent = Agent(
            None,
            deps_type=PydanticRunDeps,
            output_type=[str, DeferredToolRequests],
            defer_model_check=True,
            # ToolSearch must be attached to the reusable Agent.  PydanticAI
            # 2.31 auto-injects a search surface for deferred toolsets; passing
            # the same capability at run time causes a duplicate reserved
            # `search_tools` definition.
            capabilities=[ToolSearch(strategy="keywords")],
        )

    def updateShuiyuanClient(self, client: Any, workflow_spec: WorkflowSpec) -> None:
        """Publish the client and workflow together, retaining per-run snapshots."""
        with self._integration_lock:
            self._workflow_registry.replace(workflow_spec)
            self._shuiyuan_client = client
            self._clients.replace(shuiyuan_client=client, workflow_registry=self._workflow_registry.snapshot())

    def updateSjtuClients(
        self,
        *,
        jcourse_client: Any = None,
        jwxt_client: Any = None,
        icourse_client: Any = None,
        mysjtu_browser: Any = None,
    ) -> None:
        """Swap the SJTU integration clients (hot reload after Settings->认证).

        Per-run toolset assembly reads these attributes, so the next run picks
        up credentials saved without a process restart.
        """
        self._clients.replace(jcourse_client=jcourse_client, jwxt_client=jwxt_client,
                              icourse_client=icourse_client, mysjtu_browser=mysjtu_browser)

    def createRun(self, owner_type: str, owner_id: str) -> ActiveRun:
        handle = self._runs.createRun(OwnerKey(owner_type=owner_type, owner_id=owner_id))
        handle.policy = RunPolicy.capture(self._runtime_config)
        return handle

    def cancelHandle(self, handle: ActiveRun) -> None:
        handle.cancel()
        if self._runs.getRun(handle.run_id) is not handle and handle.task is not None:
            handle.task.cancel()

    def ownerMutation(self, owner_type: str, owner_id: str) -> Any:
        return self._runs.ownerMutation(OwnerKey(owner_type=owner_type, owner_id=owner_id))

    async def deleteOwner(self, service: Any, owner_id: str) -> bool:
        async with self._runs.ownerMutation(OwnerKey(owner_type=service.owner_type, owner_id=owner_id)):
            if not await self._repository.delete(service.owner_type, owner_id):
                return False
            await asyncio.to_thread(service.cleanup, owner_id)
            return True

    async def runStream(
        self,
        owner_type: str,
        owner_id: str,
        user_message: str,
        on_event: Callable[[Any], None] | None = None,
        *,
        allowed_tool_names: frozenset[str] | None = None,
        model: Any = None,
        allow_interactions: bool = True,
        skill_name: str | None = None,
        _timeout_guard: bool = False,
        run_handle: ActiveRun | None = None,
    ) -> str:
        handle = run_handle or self.createRun(owner_type, owner_id)
        handle.task = asyncio.current_task()
        policy = handle.policy
        if not _timeout_guard and policy.run_timeout > 0:
            handle.deadline = time.monotonic() + policy.run_timeout
            with anyio.fail_after(policy.run_timeout):
                return await self.runStream(owner_type, owner_id, user_message, on_event,
                    allowed_tool_names=allowed_tool_names, model=model,
                    allow_interactions=allow_interactions, skill_name=skill_name,
                    _timeout_guard=True, run_handle=handle)
        owner_key = handle.owner
        token, run_id = handle.cancellation_token, handle.run_id
        emit = on_event or (lambda _event: None)

        async with self._runs.hold(owner_key, wait=False) as lease:
            owner, expected_version = await self._load(owner_type, owner_id)
            if owner is None:
                raise ValueError(f"{owner_type} not found: {owner_id}")
            workspace = owner.workspace_path if owner_type == "session" else None
            await lease.acquireWorkspace(workspace)
            lease.register(
                run_id,
                token,
                handle=handle,
                on_cancel=(
                    lambda: asyncio.create_task(
                        self._interaction_broker.cancelRun(run_id)
                    )
                    if self._interaction_broker is not None
                    else None
                ),
            )
            started_at = datetime.now(timezone.utc).isoformat()
            started_clock = time.monotonic()
            original_ids = {id(message) for message in owner.history}
            native_run_ids: set[str] = set()
            run_status = "running"
            finished_duration: int | None = None

            def finishDisplay(status: str, final_text: str | None = None) -> None:
                nonlocal run_status, finished_duration
                run_status = status
                finished_duration = max(0, int((time.monotonic() - started_clock) * 1000))
                activity = {"run_id": run_id, "started_at": started_at, "status": status,
                            "duration_ms": finished_duration}
                new_messages = [message for message in owner.history
                    if message.run_id in native_run_ids
                    or (message.metadata or {}).get("run_activity", {}).get("run_id") == run_id
                    or (message.run_id is None and id(message) not in original_ids
                        and not (message.metadata or {}).get("run_activity"))]
                for message in new_messages:
                    message.metadata = {**(message.metadata or {}), "run_activity": activity}
                if final_text is not None and new_messages:
                    last = new_messages[-1]
                    last.metadata = {**(last.metadata or {}), "run_final_text": final_text}

            prompt = user_message
            auxiliary_calls: list[dict[str, Any]] = []
            auxiliary_token = auxiliaryUsage.set(auxiliary_calls)
            cancellation_context = auxiliaryCancellation.set(token)
            catalog_token = None
            client_context = self._clients.acquire()
            clients = client_context.__enter__()
            capability = None
            selected_model = None
            usage = RunUsage()
            history = owner.history[owner.compacted_up_to:]
            final_result = None
            deferred_history = None
            try:
                with anyio.fail_after(10, shield=True):
                    await self._repository.startRun(run_id, owner_type, owner_id, "conversation", {"message": user_message})
                emit(RunActivityEvent(run_id, "start", started_at))
                emit(StatusEvent(status="Thinking"))
                model_context = self._catalog.resolve(owner.model_selection) if self._catalog is not None else None
                if model_context is not None:
                    catalog_token = self._catalog.bind(model_context)
                    if not model_context.config.capabilities.tools:
                        allowed_tool_names = frozenset()
                vision_supported = model_context.config.capabilities.vision if model_context is not None else True
                # The scaffold reads the attachment store, memory files and skill
                # definitions off disk. On the one backend loop that stalls every
                # other stream, so it goes to a worker thread - the same contract
                # compactOwner follows.
                def prepareScaffold() -> list[Any]:
                    present = getattr(
                        self._context_builder, "presentNewAttachments", None
                    )
                    if callable(present):
                        present(owner)
                    return self._context_builder.build(
                        owner,
                        include_skills=owner_type == "session",
                    )

                if skill_name:
                    if owner_type != "session" or self._skill_registry is None or self._skill_registry.get(skill_name) is None:
                        raise ValueError(f"Skill not available: {skill_name}")
                    owner.selected_skill = skill_name
                    self._recordSkillUse(owner, skill_name, "explicit", user_message)
                scaffold = await asyncio.to_thread(prepareScaffold)
                instructions = self._instructions(owner, scaffold)
                history = owner.history[owner.compacted_up_to:]
                deps = PydanticRunDeps(
                    owner_id=owner_id,
                    owner_type=owner_type,
                    owner=owner,
                    permission_policy=self._permission_policy,
                    interaction_broker=self._interaction_broker,
                    run_id=run_id,
                    abort_event=handle.abort_event,
                    event_sink=emit,
                    workspace_manager=self._workspace_manager,
                    command_executor=self._command_executor,
                    command_options=(self._command_executor.options(policy.shell, policy.command_timeout) if self._command_executor and owner_type == "session" else None),
                    attachment_service=self._attachment_service,
                    download_registry=self._download_registry,
                    skill_registry=self._skill_registry,
                    workflow_registry=clients["workflow_registry"],
                    workflow_run_store=self._workflow_run_store,
                    canvas_client=self._canvas_client,
                    auxiliary_llm=self._auxiliary_llm,
                    shuiyuan_client=clients["shuiyuan_client"],
                    jcourse_client=clients["jcourse_client"],
                    jwxt_client=clients["jwxt_client"],
                    icourse_client=clients["icourse_client"],
                    mysjtu_browser=clients["mysjtu_browser"],
                    web_search_client=self._web_search_client,
                    comfyui_client=self._comfyui_client,
                )
                if self._workspace_manager is not None and workspace:
                    self._workspace_manager.ensureBound(owner_id, workspace)
                selected_model = model or self._resolveModel(owner, policy)
                prompt = await self._promptWithAttachments(
                    owner,
                    user_message,
                    vision_supported,
                )
                toolsets = buildHarnessToolsets(
                    harnessProfile(owner_type), deps,
                    extra_toolsets=self._extra_toolsets,
                    mcp_toolsets=self._mcp_toolsets,
                    restrictions=allowed_tool_names,
                )
                if deps.command_options and owner_type == "session":
                    options = deps.command_options
                    instructions += (f"\n当前命令 Shell：{options.shell.executable}（{options.shell.family} 语法）。"
                        f"默认超时 {options.default_timeout} 秒。每次独立执行，workdir 基于 Session workspace；cd/export/激活不跨调用保留。"
                        "仅前台非交互命令；未启用 OS sandbox。")
                instructions += "\n工具结果统一包含 truncated/content；truncated=true 表示尾部省略，不能声称完整阅读。补读使用原业务工具。"
                capability = RuntimeCapability(owner, self._compaction_manager, model_context.config if model_context else None, emit, self._repository, run_id=run_id, max_retries=policy.max_retries)
                final_result = None
                deferred_history = None
                usage = RunUsage()
                usage_limits = UsageLimits(request_limit=policy.max_model_requests, tool_calls_limit=policy.max_tool_calls, total_tokens_limit=policy.max_total_tokens or None)
                while True:
                    native_run_id = str(uuid.uuid4())
                    native_run_ids.add(native_run_id)
                    with capture_run_messages() as captured_messages:
                        async with self._agent.run_stream_events(
                            prompt if deferred_history is None else None,
                            message_history=(
                                history
                                if deferred_history is None
                                else deferred_history[0]
                            ),
                            model=selected_model,
                            run_id=native_run_id,
                            retries=policy.max_retries,
                            instructions=instructions if deferred_history is None else None,
                            deps=deps,
                            capabilities=[capability],
                            toolsets=toolsets,
                            cancellation_token=token,
                            usage_limits=usage_limits,
                            usage=usage,
                            deferred_tool_results=(
                                deferred_history[1]
                                if isinstance(deferred_history, tuple)
                                else None
                            ),
                        ) as events:
                            final_result = None
                            async for event in events:
                                if isinstance(event, PartStartEvent) and event.index == 0:
                                    emit(RunActivityEvent(run_id, "response", started_at))
                                if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart) and event.part.content:
                                    emit(AssistantDeltaEvent(text=event.part.content))
                                if isinstance(event, PartDeltaEvent) and isinstance(
                                    event.delta, TextPartDelta
                                ):
                                    emit(AssistantDeltaEvent(
                                        text=event.delta.content_delta
                                    ))
                                elif isinstance(event, FunctionToolCallEvent):
                                    emit(ToolCallEvent(
                                        tool_call_id=event.tool_call_id,
                                        tool_name=event.part.tool_name,
                                        arguments=event.part.args_as_dict(),
                                    ))
                                    emit(StatusEvent(status="Calling Tool"))
                                elif isinstance(event, FunctionToolResultEvent):
                                    part = event.part
                                    if isinstance(part, RetryPromptPart):
                                        # Validation failures / ModelRetry surface
                                        # as a retry prompt: error feedback for the
                                        # model, not a successful tool return.
                                        emit(ToolResultEvent(
                                            tool_call_id=event.tool_call_id,
                                            tool_name=part.tool_name or "",
                                            result=str(part.content),
                                            is_error=True,
                                        ))
                                    else:
                                        emit(ToolResultEvent(
                                            tool_call_id=event.tool_call_id,
                                            tool_name=part.tool_name,
                                            result=serialize(part.content) if not isinstance(part.content, str) else part.content,
                                            is_error=part.outcome != "success",
                                        ))
                                        for image in imageRefsFromToolMetadata(
                                            getattr(part, "metadata", None),
                                        ):
                                            emit(ImageEvent(
                                                attachment_id=image["attachment_id"],
                                                filename=image["filename"],
                                                mime_type=image["mime_type"],
                                            ))
                                elif isinstance(event, AgentRunResultEvent):
                                    final_result = event.result
                    if final_result is None:
                        raise RuntimeError("PydanticAI stream ended without a result")
                    if not isinstance(final_result.output, DeferredToolRequests):
                        break
                    if self._interaction_broker is None:
                        raise RuntimeError("Deferred tool call requires an interaction broker")
                    approvals: dict[str, bool] = {}
                    deferred_calls: dict[str, Any] = {}
                    for request in final_result.output.calls:
                        if handle.abort_event.is_set():
                            raise asyncio.CancelledError
                        if not allow_interactions:
                            deferred_calls[request.tool_call_id] = (
                                "ask_user is unavailable in unattended mode"
                            )
                            continue
                        args = request.args_as_dict()
                        # Explicit null is valid for ask_user's optional options.
                        # Use one normalized payload for persistence and SSE.
                        options = [str(value) for value in (args.get("options") or [])]
                        payload = {
                            "question": str(args.get("question", "")),
                            "options": options,
                            "allow_chat": bool(args.get("allow_chat", True)),
                        }
                        interaction = await self._interaction_broker.create(
                            run_id,
                            "ask_user",
                            request.tool_call_id,
                            payload,
                            owner_type=owner_type, owner_id=owner_id,
                        )
                        if self._repository is not None and expected_version is not None:
                            await self._repository.createInteraction(
                                interaction.interaction_id,
                                run_id,
                                "ask_user",
                                request.tool_call_id,
                                interaction.payload,
                            )
                        emit(AskUserRequiredEvent(
                            ask_id=interaction.interaction_id,
                            tool_call_id=request.tool_call_id,
                            question=payload["question"],
                            options=options,
                            allow_chat=payload["allow_chat"],
                        ))
                        answer = await self._interaction_broker.wait(
                            interaction.interaction_id
                        )
                        if self._repository is not None and expected_version is not None:
                            await self._repository.resolveInteraction(
                                interaction.interaction_id,
                                "answered",
                                {"answer": answer},
                            )
                        deferred_calls[request.tool_call_id] = answer
                    for request in final_result.output.approvals:
                        if handle.abort_event.is_set():
                            raise asyncio.CancelledError
                        if not allow_interactions:
                            approvals[request.tool_call_id] = False
                            continue
                        metadata = final_result.output.metadata.get(request.tool_call_id, {}) if final_result.output.metadata else {}
                        approval_arguments = metadata.get("arguments", request.args_as_dict())
                        interaction = await self._interaction_broker.create(
                            run_id,
                            "approval",
                            request.tool_call_id,
                            {
                                "tool_name": request.tool_name,
                                "arguments": approval_arguments,
                                "risk_hint":riskHint(request.tool_name, approval_arguments),
                                "risk_hint_ui":messageDescriptor(riskHint(request.tool_name, approval_arguments)),
                            },
                            owner_type=owner_type, owner_id=owner_id,
                        )
                        if self._repository is not None and expected_version is not None:
                            await self._repository.createInteraction(
                                interaction.interaction_id,
                                run_id,
                                "approval",
                                request.tool_call_id,
                                interaction.payload,
                            )
                        emit(ApprovalRequiredEvent(
                            approval_id=interaction.interaction_id,
                            tool_name=request.tool_name,
                            arguments=approval_arguments,
                            risk_hint=riskHint(request.tool_name, approval_arguments),
                        ))
                        timeout = self._approvalTimeout()
                        try:
                            decision = await self._awaitDecision(
                                interaction.interaction_id, timeout
                            )
                        except TimeoutError:
                            # Silence is not consent, but it must not be a hang
                            # either: deny it the way a rejection would and tell
                            # the frontend its card is no longer actionable.
                            decision = {
                                "approved": False,
                                "reason": f"no answer within {timeout}s",
                            }
                            emit(ApprovalExpiredEvent(
                                approval_id=interaction.interaction_id,
                                tool_name=request.tool_name,
                                timeout_seconds=timeout,
                            ))
                        except asyncio.CancelledError:
                            decision = {"approved": False}
                        approved = bool(
                            decision.get("approved", decision)
                            if isinstance(decision, dict)
                            else decision
                        )
                        if self._repository is not None and expected_version is not None:
                            await self._repository.resolveInteraction(
                                interaction.interaction_id,
                                "approved" if approved else "rejected",
                                decision if isinstance(decision, dict) else {"approved": decision},
                            )
                        if approved:
                            approvals[request.tool_call_id] = True
                        else:
                            # Preserve the user's rejection reason so the model
                            # can adjust; a bare False normalizes to the generic
                            # "The tool call was denied." with no context.
                            reason = (
                                str(decision.get("reason", "")).strip()
                                if isinstance(decision, dict) else ""
                            )
                            approvals[request.tool_call_id] = (
                                ToolDenied(
                                    message=f"The user rejected this tool call. Reason: {reason}"
                                )
                                if reason else False
                            )
                    deferred_history = (
                        final_result.all_messages(),
                        DeferredToolResults(
                            calls=deferred_calls,
                            approvals=approvals,
                        ),
                    )
                capability.capture(final_result.all_messages())
                finishDisplay("completed", str(final_result.output))
                await self._save(owner_type, owner_id, owner, expected_version, run_id=run_id,
                    status="completed", usage={"main": asdict(usage), "auxiliary": auxiliary_calls,
                                              "diagnostics": capability.diagnostics()})
                emit(AssistantDoneEvent(text=str(final_result.output)))
                emit(StatusEvent(status="Idle"))
                return str(final_result.output)
            except (RunCancelled, asyncio.CancelledError) as cancelled:
                handle.cancel()
                if isinstance(cancelled, RunCancelled):
                    cancelled_history = cancelled.all_messages()
                else:
                    cancelled_history = captured_messages if "captured_messages" in locals() and captured_messages else (
                        deferred_history[0] if isinstance(deferred_history, tuple) else history)
                if capability is not None:
                    capability.capture(cancelled_history)
                # Deferred requests have left the native graph, but their calls
                # were interrupted just as surely as a cancelled stream was.
                from pydantic_ai.messages import ToolCallPart, ToolReturnPart
                returns = {part.tool_call_id for message in owner.history for part in message.parts
                           if isinstance(part, (ToolReturnPart, RetryPromptPart))}
                for message in owner.history:
                    if isinstance(message, ModelResponse) and message.run_id in native_run_ids and any(
                        isinstance(part, ToolCallPart) and part.tool_call_id not in returns for part in message.parts
                    ):
                        message.state = "interrupted"
                if not any(message.run_id in native_run_ids and any(isinstance(part, UserPromptPart) for part in message.parts)
                           for message in owner.history):
                    owner.history.append(ModelRequest(parts=[UserPromptPart(content=prompt)], metadata={"run_activity":{"run_id":run_id}}))
                timed_out = handle.deadline is not None and time.monotonic() >= handle.deadline
                status = "failed" if timed_out else "cancelled"
                if timed_out:
                    owner.history.append(ModelResponse(parts=[TextPart(content="Run timed out")],
                        metadata={"error":True,"error_ui":{"code":"errors.timeout","params":{}}}))
                finishDisplay(status)
                await self._save(owner_type, owner_id, owner, expected_version, run_id=run_id, status=status,
                    usage={"main": asdict(usage), "auxiliary": auxiliary_calls,
                           "diagnostics": capability.diagnostics() if capability else {}})
                if timed_out:
                    if isinstance(cancelled, RunCancelled):
                        raise TimeoutError(LocalizedText("errors.timeout", "Run timed out")) from cancelled
                    raise
                emit(AssistantDoneEvent(text=""))
                emit(StatusEvent(status="Idle"))
                return LocalizedText("errors.runCancelled", "(aborted)")
            except Exception as error:
                if getattr(error, "ui_descriptor", {}).get("code") in {"errors.historySave", "errors.historyConflict"}:
                    finishDisplay("failed")
                    with anyio.move_on_after(10, shield=True):
                        await self._repository.finishRun(run_id, "failed", error="History commit failed")
                    raise
                # Persist the failed turn: the user message and an error
                # notice stay in native history so reload preserves the error
                # card. Metadata distinguishes failures from ordinary text.
                # Persistence failures must not mask the original error.
                try:
                    if "captured_messages" in locals() and captured_messages and capability is not None:
                        capability.capture(captured_messages)
                    from pydantic_ai.exceptions import UsageLimitExceeded
                    limited = isinstance(error, UsageLimitExceeded)
                    message = f"达到本轮上限：{error}。已保存进展，可发送‘继续’。" if limited else str(error)
                    error_ui = {"code":"errors.runLimit","params":{}} if limited else capability.failureDescriptor(error) if capability is not None else errorDescriptor(error,"errors.agentFailed")
                    if not limited:
                        message = errorDescriptor(error)["message"]
                    error.ui_descriptor = error_ui
                    if capability is not None and capability.messages:
                        owner.history.append(ModelResponse(parts=[TextPart(content=message)], metadata={"error": True, "error_ui":error_ui, **({"limit_reached": True} if limited else {})}))
                    else:
                        await self._persistFailedTurn(owner, prompt, message, error_ui)
                    finishDisplay("limited" if limited else "failed")
                    await self._save(owner_type, owner_id, owner, expected_version, run_id=run_id,
                        status="limited" if limited else "failed", error=str(error),
                        usage={"main":asdict(usage),"auxiliary":auxiliary_calls,
                               "diagnostics":capability.diagnostics() if capability else {}})
                    error.history_persisted = True
                except Exception as persist_error:
                    persist_error.ui_descriptor = getattr(persist_error, "ui_descriptor", {"code":"errors.historySave","params":{}})
                    with anyio.move_on_after(10, shield=True):
                        await self._repository.finishRun(run_id, "failed", error="History commit failed")
                    raise persist_error from error
                if isinstance(error, UsageLimitExceeded):
                    emit(AssistantDoneEvent(text=message, ui_message=error_ui))
                    emit(StatusEvent(status="Idle"))
                    return LocalizedText("errors.runLimit", message)
                raise
            finally:
                handle.status = run_status if run_status != "running" else "failed"
                emit(RunActivityEvent(run_id, "end", started_at,
                    run_status if run_status != "running" else "failed",
                    finished_duration if finished_duration is not None else max(0, int((time.monotonic() - started_clock) * 1000))))
                auxiliaryUsage.reset(auxiliary_token)
                auxiliaryCancellation.reset(cancellation_context)
                if catalog_token is not None:
                    self._catalog.reset(catalog_token)
                if selected_model is not None and model is None:
                    with anyio.move_on_after(10, shield=True):
                        await closePydanticModel(selected_model)
                handle.abort_event.set()
                token.cancel()
                client_context.__exit__(None, None, None)
                if self._interaction_broker is not None:
                    with anyio.move_on_after(10, shield=True):
                        await self._interaction_broker.cancelRun(run_id)

    def abort(self, owner_type: str, owner_id: str, run_id: str | None = None) -> bool:
        owner = OwnerKey(owner_type=owner_type, owner_id=owner_id)
        active = self._runs.getOwner(owner)
        if active is None or (run_id is not None and active.run_id != run_id):
            return False
        return self._runs.cancelRun(active.run_id)

    async def aclose(self) -> None:
        active = self._runs.activeRuns()
        for handle in active:
            handle.cancel()
        with anyio.move_on_after(10, shield=True):
            await asyncio.gather(*(handle.completion_event.wait() for handle in active))
        self._clients.close()

    async def abortAndWait(self, owner_type: str, owner_id: str, timeout: float = 10.0,
                           run_id: str | None = None) -> bool:
        owner = OwnerKey(owner_type=owner_type, owner_id=owner_id)
        active = self._runs.getOwner(owner)
        if active is None or (run_id is not None and active.run_id != run_id):
            return False
        active.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(active.completion_event.wait()), timeout)
        except TimeoutError:
            return False
        return True

    def isBusy(self, owner_type: str, owner_id: str) -> bool:
        return self._runs.isOwnerHeld(OwnerKey(owner_type=owner_type, owner_id=owner_id))

    def _approvalTimeout(self) -> int:
        """Seconds an unanswered approval stays open; <=0 waits forever."""
        return (
            self._permission_policy.approvalTimeout
            if self._permission_policy is not None else 0
        )

    async def _awaitDecision(self, interaction_id: str, timeout: int) -> Any:
        """Wait for a decision, giving up at ``timeout``.

        ``wait_for`` cancels the broker's waiter on timeout, which is what drops
        the pending interaction: a decision arriving afterwards has nothing to
        resolve and the gateway answers it with a 404.
        """
        waiter = self._interaction_broker.wait(interaction_id)
        if timeout <= 0:
            return await waiter
        return await asyncio.wait_for(waiter, timeout)

    async def compactOwner(self, owner_type: str, owner_id: str) -> dict[str, Any]:
        if self._compaction_manager is None:
            raise RuntimeError("Compaction is not configured")
        async with self._runs.hold(OwnerKey(owner_type=owner_type, owner_id=owner_id), wait=False) as lease:
            owner, expected_version = await self._load(owner_type, owner_id)
            if owner is None:
                raise ValueError(f"{owner_type} not found: {owner_id}")
            await lease.acquireWorkspace(owner.workspace_path if owner_type == "session" else None)
            binding = self._catalog.activate(owner.model_selection) if self._catalog is not None else nullcontext()
            with binding:
                context = await asyncio.to_thread(
                    self._context_builder.build,
                    owner,
                    owner_type == "session",
                )
                result = await asyncio.to_thread(
                    self._compaction_manager.compactNow,
                    owner,
                    context,
                    [],
                )
                if result.get("compacted", 0) > 0:
                    await self._save(owner_type, owner_id, owner, expected_version)
                return result

    @staticmethod
    def _instructions(owner: ConversationRecord, scaffold: list[Any]) -> str:
        history_ids = {id(message) for message in owner.history}
        return "\n\n".join(part.content for message in scaffold if id(message) not in history_ids
                            for part in message.parts if isinstance(part, SystemPromptPart) and not part.content.startswith("[Summary] "))

    @staticmethod
    def _recordSkillUse(owner: ConversationRecord, skill_name: str, source: str, task: str, reason: str = "") -> None:
        from datetime import datetime, timezone
        owner.skill_usage.append({"skill_name": skill_name, "source": source, "user_task": task,
                                 "reason": reason, "created_at": datetime.now(timezone.utc).isoformat()})

    async def _load(self, owner_type: str, owner_id: str) -> tuple[ConversationRecord | None, int | None]:
        record = await self._repository.get(owner_type, owner_id)
        return record, record.version if record is not None else None

    async def _save(self, owner_type: str, owner_id: str, owner: ConversationRecord,
                    expected_version: int, **outcome: Any) -> None:
        try:
            with anyio.move_on_after(10, shield=True) as scope:
                await self._repository.commitHistory(owner, owner.history_revision, **outcome)
            if scope.cancel_called:
                raise TimeoutError("History commit timed out")
        except Exception as error:
            error.ui_descriptor = {"code":"errors.historyConflict" if isinstance(error, ConversationConflictError) else "errors.historySave", "params":{}}
            raise

    async def _promptWithAttachments(
        self,
        owner: ConversationRecord,
        user_message: str,
        vision_supported: bool,
    ) -> str | list[Any]:
        service = self._attachment_service
        if service is None:
            return user_message
        try:
            attachments = await asyncio.to_thread(service.list, owner.owner_id)
        except Exception:
            return user_message
        bound: set[str] = set()
        for message in owner.history:
            for part in message.parts:
                if isinstance(part, UserPromptPart):
                    _, ids = userPromptTextAndIds(part.content)
                    bound.update(ids)
        native_attachments = [
            attachment
            for attachment in attachments
            if (getattr(attachment, "mime_type", "").startswith("image/")
                or attachment.mime_type == "application/pdf"
                or attachment.filename.lower().endswith(".pdf"))
            and getattr(attachment, "attachment_id", "") not in bound
        ]
        if not native_attachments:
            return user_message

        if not vision_supported and not any(a.mime_type == "application/pdf" or a.filename.lower().endswith(".pdf") for a in native_attachments):
            return (
                user_message
                + f"\n\n[当前模型不支持视觉输入，{len(native_attachments)} 个图片附件未包含在请求中。]"
            )

        binary_inputs: list[BinaryContent] = []
        ids: list[str] = []
        for attachment in native_attachments:
            data = await asyncio.to_thread(service.loadContent, owner.owner_id, attachment.attachment_id)
            if not data:
                raise ValueError(f"Attachment content missing: {attachment.filename}")
            is_pdf = attachment.mime_type == "application/pdf" or attachment.filename.lower().endswith(".pdf")
            if is_pdf:
                if len(data) > 32 * 1024 * 1024:
                    raise ValueError(LocalizedText("errors.pdfTooLarge", "PDF exceeds the 32 MiB input limit"))
                if not data.startswith(b"%PDF-"):
                    raise ValueError(LocalizedText("errors.pdfInvalid", "Invalid PDF file"))
            else:
                if not vision_supported:
                    raise ValueError(LocalizedText("errors.imageUnsupported", "The current model does not support image input"))
                self._context_builder.validateImage(data, attachment.mime_type)
            ids.append(attachment.attachment_id)
            binary_inputs.append(BinaryContent(data=data, media_type="application/pdf" if is_pdf else attachment.mime_type, identifier=attachment.attachment_id))
        return [TextContent(content=user_message, metadata={"attachment_ids": ids}), *binary_inputs]

    async def _persistFailedTurn(self, owner: ConversationRecord, prompt: Any, error_text: str, error_ui: dict[str, Any] | None = None) -> None:
        owner.history.extend([ModelRequest(parts=[UserPromptPart(content=prompt)]),
                              ModelResponse(parts=[TextPart(content=error_text)], metadata={"error": True, **({"error_ui":error_ui} if error_ui else {})})])

    def _resolveModel(self, owner: ConversationRecord, policy: RunPolicy | None = None) -> Any:
        if self._model_resolver is not None:
            return self._model_resolver(owner)
        if self._catalog is None:
            raise RuntimeError("A PydanticAI model or ModelCatalog is required")
        policy = policy or RunPolicy.capture(self._runtime_config)
        context = self._catalog.currentContext()
        config = context.config
        effort = context.options.effort
        reasoning = config.reasoning
        if config.type == "openai":
            settings: dict[str, Any] = {
                "max_tokens": config.max_tokens,
            }
            settings["timeout"] = policy.model_timeout
            if reasoning.wire_format == "reasoning_effort":
                settings["openai_reasoning_effort"] = effort
            elif reasoning.wire_format in {"openrouter_reasoning", "enable_thinking"}:
                body: dict[str, Any] = {"reasoning": {"effort": effort}}
                if reasoning.wire_format == "enable_thinking":
                    body = {"enable_thinking": True}
                    budget = reasoning.budgets.get(effort)
                    if budget is not None:
                        body["thinking_budget"] = budget
                settings["extra_body"] = body
            return buildPydanticModel(config, settings)
        if config.type == "anthropic":
            settings = {
                "max_tokens": config.max_tokens,
            }
            settings["timeout"] = policy.model_timeout
            if reasoning.wire_format == "anthropic_thinking":
                budget = reasoning.budgets.get(effort)
                if budget is None:
                    raise ValueError(f"No thinking budget configured for effort {effort}")
                settings["anthropic_thinking"] = {
                    "type": "enabled",
                    "budget_tokens": budget,
                }
            elif reasoning.wire_format == "reasoning_effort":
                settings["anthropic_effort"] = effort
            elif reasoning.wire_format in {"openrouter_reasoning", "enable_thinking"}:
                settings["extra_body"] = (
                    {"reasoning": {"effort": effort}}
                    if reasoning.wire_format == "openrouter_reasoning"
                    else {"enable_thinking": True}
                )
            return buildPydanticModel(config, settings)
        raise RuntimeError(f"Unsupported model type: {config.type}")
