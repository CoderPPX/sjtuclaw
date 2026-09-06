from __future__ import annotations

import asyncio
import anyio
from pathlib import Path
from typing import Any, Callable
import uuid

from pydantic_ai import (
    Agent,
    AgentRunResultEvent,
    CancellationToken,
    DeferredToolRequests,
    DeferredToolResults,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    RunCancelled,
    TextPartDelta,
    BinaryContent,
    TextContent,
    UsageLimits,
)
from pydantic_ai.capabilities import ToolSearch

from agent.conversations.Conversation import OwnerKey
from agent.conversations.HistoryCodec import (
    historyToLegacyMessages,
    legacyMessagesToHistory,
)
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.PydanticModelFactory import buildPydanticModel
from agent.runtime.RunRegistry import RunRegistry
from agent.runtime.Conversation import Conversation
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent,
    AssistantDoneEvent,
    AskUserRequiredEvent,
    ApprovalRequiredEvent,
    StatusEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent.runtime.Messages import SystemMessage, UserMessage
from agent.runtime.RunDeps import PydanticRunDeps
from agent.tools.AsyncWorkspaceToolset import buildAsyncWorkspaceToolset
from agent.tools.AsyncSkillToolset import buildAsyncSkillToolset
from agent.tools.AsyncAttachmentToolset import buildAsyncAttachmentToolset
from agent.tools.AsyncInteractionToolset import buildAsyncInteractionToolset
from agent.tools.AsyncWorkflowToolset import buildAsyncWorkflowToolset
from agent.tools.AsyncCanvasToolset import buildAsyncCanvasToolset
from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset
from agent.tools.AsyncShuiyuanCultureToolset import buildAsyncShuiyuanCultureToolset
from agent.tools.AsyncSjtuToolset import buildAsyncSjtuToolsets
from agent.tools.AsyncWebSearchToolset import buildAsyncWebSearchToolset
from agent.context.Summary import Summary


class _RepositoryOwnerView:
    """Compatibility view while ContextBuilder/tools move to typed deps."""

    def __init__(self, record: Any) -> None:
        self.record = record
        self.conversation = Conversation()
        self.conversation._messages = historyToLegacyMessages(record.history)  # noqa: SLF001
        self._selected_skill = None
        self._presented_attachment_ids = set(record.presented_attachment_ids)
        self._summary = Summary(content=record.summary) if record.summary else None

    @property
    def sessionId(self) -> str:
        return self.record.owner_id

    @property
    def chatId(self) -> str:
        return self.record.owner_id

    @property
    def title(self) -> str:
        return self.record.title

    @title.setter
    def title(self, value: str) -> None:
        self.record.title = value

    @property
    def workspacePath(self) -> str:
        return self.record.workspace_path or ""

    @property
    def approvalMode(self) -> str:
        return self.record.approval_mode

    @property
    def modelSelection(self) -> dict[str, Any] | None:
        return self.record.model_selection

    @property
    def summary(self) -> Summary | None:
        return self._summary

    @property
    def compactedUpTo(self) -> int:
        return self.record.compacted_up_to

    @property
    def presentedAttachmentIds(self) -> set[str]:
        return self._presented_attachment_ids

    @property
    def selectedSkill(self) -> str | None:
        return self._selected_skill

    @selectedSkill.setter
    def selectedSkill(self, value: str | None) -> None:
        self._selected_skill = value

    @property
    def skillUsageRecords(self) -> list[dict[str, Any]]:
        return self.record.skill_usage

    def markAttachmentPresented(self, attachment_id: str) -> None:
        self._presented_attachment_ids.add(attachment_id)


class PydanticConversationRunner:
    """Migration runner using PydanticAI while domain stores are being moved."""

    def __init__(
        self,
        *,
        session_manager: Any,
        chat_manager: Any,
        context_builder: Any,
        extra_toolsets: list[Any] | None = None,
        model_catalog: ModelCatalog | None = None,
        run_registry: RunRegistry | None = None,
        model_resolver: Callable[[Any], Any] | None = None,
        permission_policy: PermissionPolicy | None = None,
        interaction_broker: InteractionBroker | None = None,
        repository: Any = None,
        workspace_manager: Any = None,
        shell_manager: Any = None,
        attachment_service: Any = None,
        document_parser: Any = None,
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
        runtime_config: Any = None,
        compaction_manager: Any = None,
    ) -> None:
        self._sessions = session_manager
        self._chats = chat_manager
        self._context_builder = context_builder
        self._extra_toolsets = list(extra_toolsets or [])
        self._catalog = model_catalog
        self._runs = run_registry or RunRegistry()
        self._model_resolver = model_resolver
        self._permission_policy = permission_policy
        self._interaction_broker = interaction_broker
        self._repository = repository
        self._workspace_manager = workspace_manager
        self._shell_manager = shell_manager
        self._attachment_service = attachment_service
        self._document_parser = document_parser
        self._download_registry = download_registry
        self._mcp_toolsets = list(mcp_toolsets or [])
        self._skill_registry = skill_registry
        self._workflow_registry = workflow_registry
        self._workflow_run_store = workflow_run_store
        self._canvas_client = canvas_client
        self._auxiliary_llm = auxiliary_llm
        self._shuiyuan_client = shuiyuan_client
        self._jcourse_client = jcourse_client
        self._jwxt_client = jwxt_client
        self._icourse_client = icourse_client
        self._mysjtu_browser = mysjtu_browser
        self._web_search_client = web_search_client
        self._runtime_config = runtime_config
        self._compaction_manager = compaction_manager
        self._agent = Agent(
            None,
            deps_type=PydanticRunDeps,
            output_type=[str, DeferredToolRequests],
            defer_model_check=True,
            retries={"tools": 1, "output": 1},
            # ToolSearch must be attached to the reusable Agent.  PydanticAI
            # 2.31 auto-injects a search surface for deferred toolsets; passing
            # the same capability at run time causes a duplicate reserved
            # `search_tools` definition.
            capabilities=[ToolSearch(strategy="keywords")],
        )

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
        self._jcourse_client = jcourse_client
        self._jwxt_client = jwxt_client
        self._icourse_client = icourse_client
        self._mysjtu_browser = mysjtu_browser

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
    ) -> str:
        if (
            not _timeout_guard
            and self._runtime_config is not None
            and self._runtime_config.agentRunTimeoutSeconds > 0
        ):
            with anyio.fail_after(self._runtime_config.agentRunTimeoutSeconds):
                return await self.runStream(
                    owner_type,
                    owner_id,
                    user_message,
                    on_event,
                    allowed_tool_names=allowed_tool_names,
                    model=model,
                    allow_interactions=allow_interactions,
                    skill_name=skill_name,
                    _timeout_guard=True,
                )
        owner, expected_version = await self._load(owner_type, owner_id)
        if owner is None:
            raise ValueError(f"{owner_type} not found: {owner_id}")
        owner_key = OwnerKey(owner_type=owner_type, owner_id=owner_id)
        workspace = getattr(owner, "workspacePath", None) if owner_type == "session" else None
        token = CancellationToken()
        run_id = str(uuid.uuid4())
        emit = on_event or (lambda _event: None)

        async with self._runs.hold(owner_key, workspace, wait=False) as lease:
            lease.register(
                run_id,
                token,
                on_cancel=(
                    lambda: asyncio.create_task(
                        self._interaction_broker.cancelRun(run_id)
                    )
                    if self._interaction_broker is not None
                    else None
                ),
            )
            if self._repository is not None and expected_version is not None:
                await self._repository.startRun(
                    run_id,
                    owner_type,
                    owner_id,
                    "conversation",
                    {"message": user_message},
                )
            emit(StatusEvent(status="Thinking"))
            present_attachments = getattr(
                self._context_builder, "presentNewAttachments", None
            )
            if callable(present_attachments):
                present_attachments(owner)
            scaffold = self._context_builder.build(
                owner,
                include_skills=owner_type == "session",
            )
            history = legacyMessagesToHistory(owner.conversation.getMessages())
            instructions = "\n\n".join(
                message.content
                for message in scaffold
                if isinstance(message, SystemMessage) and message.content
            )
            deps = PydanticRunDeps(
                owner_id=owner_id,
                owner_type=owner_type,
                owner=owner,
                permission_policy=self._permission_policy,
                interaction_broker=self._interaction_broker,
                run_id=run_id,
                event_sink=emit,
                workspace_manager=self._workspace_manager,
                shell_manager=self._shell_manager,
                attachment_service=self._attachment_service,
                document_parser=self._document_parser,
                download_registry=self._download_registry,
                skill_registry=self._skill_registry,
                workflow_registry=self._workflow_registry,
                workflow_run_store=self._workflow_run_store,
                canvas_client=self._canvas_client,
                auxiliary_llm=self._auxiliary_llm,
                shuiyuan_client=self._shuiyuan_client,
                jcourse_client=self._jcourse_client,
                jwxt_client=self._jwxt_client,
                icourse_client=self._icourse_client,
                mysjtu_browser=self._mysjtu_browser,
                web_search_client=self._web_search_client,
            )
            if self._workspace_manager is not None and workspace:
                self._workspace_manager.ensureBound(owner_id, workspace)
            if skill_name and self._skill_registry is not None:
                if self._skill_registry.get(skill_name) is not None:
                    owner.selectedSkill = skill_name
            selected_model = model or self._resolveModel(owner)
            prompt = await self._promptWithAttachments(
                owner,
                user_message,
                selected_model,
            )
            has_attachments = False
            if self._attachment_service is not None:
                try:
                    has_attachments = bool(
                        await asyncio.to_thread(
                            self._attachment_service.list,
                            owner_id,
                        )
                    )
                except Exception:
                    has_attachments = False

            def filter_toolset(toolset: Any) -> Any:
                if allowed_tool_names is None:
                    return toolset
                return toolset.filtered(
                    lambda _ctx, definition: definition.name in allowed_tool_names
                )

            toolsets = [filter_toolset(toolset) for toolset in self._extra_toolsets]

            def add_toolset(toolset: Any, *, deferred: bool = False) -> None:
                if deferred:
                    toolset = toolset.defer_loading()
                toolsets.insert(0, filter_toolset(toolset))

            if owner_type == "session" and self._workspace_manager is not None:
                add_toolset(buildAsyncWorkspaceToolset())
            if owner_type == "session" and self._skill_registry is not None:
                add_toolset(buildAsyncSkillToolset())
            if has_attachments:
                add_toolset(buildAsyncAttachmentToolset(
                    include_workspace_writes=owner_type == "session"
                ))
            if self._interaction_broker is not None:
                add_toolset(buildAsyncInteractionToolset())
            if owner_type == "chat":
                add_toolset(buildAsyncShuiyuanCultureToolset())
            if self._workflow_registry is not None:
                add_toolset(
                    buildAsyncWorkflowToolset(),
                    deferred=owner_type == "session",
                )
            if self._canvas_client is not None:
                add_toolset(
                    buildAsyncCanvasToolset(include_writes=owner_type == "session"),
                    deferred=owner_type == "session",
                )
            if self._shuiyuan_client is not None:
                add_toolset(
                    buildAsyncShuiyuanToolset(
                        include_writes=(
                            owner_type == "session"
                            or allowed_tool_names is None
                            or bool(allowed_tool_names & frozenset({
                                "like_shuiyuan_post",
                                "react_shuiyuan_post",
                                "create_shuiyuan_topic",
                                "reply_shuiyuan",
                            }))
                        ),
                        include_images=(
                            owner_type == "session"
                            or allowed_tool_names is None
                            or "extract_shuiyuan_images" in allowed_tool_names
                        ),
                    ),
                    deferred=owner_type == "session",
                )
            for _sjtu_toolset in buildAsyncSjtuToolsets(
                jcourse_client=self._jcourse_client,
                jwxt_client=self._jwxt_client,
                icourse_client=self._icourse_client,
                mysjtu_browser=self._mysjtu_browser,
            ):
                add_toolset(_sjtu_toolset, deferred=owner_type == "session")
            if self._web_search_client is not None:
                add_toolset(
                    buildAsyncWebSearchToolset(),
                    deferred=owner_type == "session",
                )
            if owner_type == "session":
                for toolset in self._mcp_toolsets:
                    add_toolset(toolset, deferred=True)
            final_result = None
            deferred_history = None
            try:
                while True:
                    with self._agent.parallel_tool_call_execution_mode("sequential"):
                        async with self._agent.run_stream_events(
                            prompt if deferred_history is None else None,
                            message_history=(
                                history
                                if deferred_history is None
                                else deferred_history[0]
                            ),
                            model=selected_model,
                            instructions=instructions if deferred_history is None else None,
                            deps=deps,
                            toolsets=toolsets,
                            cancellation_token=token,
                            usage_limits=self._usageLimits(),
                            deferred_tool_results=(
                                deferred_history[1]
                                if isinstance(deferred_history, tuple)
                                else None
                            ),
                        ) as events:
                            final_result = None
                            async for event in events:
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
                                    content = str(event.part.content)
                                    emit(ToolResultEvent(
                                        tool_call_id=event.tool_call_id,
                                        tool_name=event.part.tool_name,
                                        result=content,
                                        is_error=event.part.outcome != "success",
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
                        if not allow_interactions:
                            deferred_calls[request.tool_call_id] = (
                                "ask_user is unavailable in unattended mode"
                            )
                            continue
                        interaction = await self._interaction_broker.create(
                            run_id,
                            "ask_user",
                            request.tool_call_id,
                            {
                                "question": str(request.args_as_dict().get("question", "")),
                                "options": request.args_as_dict().get("options", []),
                                "allow_chat": bool(request.args_as_dict().get("allow_chat", True)),
                            },
                        )
                        if self._repository is not None and expected_version is not None:
                            await self._repository.createInteraction(
                                interaction.interaction_id,
                                run_id,
                                "ask_user",
                                request.tool_call_id,
                                interaction.payload,
                            )
                        args = request.args_as_dict()
                        emit(AskUserRequiredEvent(
                            ask_id=interaction.interaction_id,
                            tool_call_id=request.tool_call_id,
                            question=str(args.get("question", "")),
                            options=[str(value) for value in args.get("options", [])],
                            allow_chat=bool(args.get("allow_chat", True)),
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
                        if not allow_interactions:
                            approvals[request.tool_call_id] = False
                            continue
                        interaction = await self._interaction_broker.create(
                            run_id,
                            "approval",
                            request.tool_call_id,
                            {
                                "tool_name": request.tool_name,
                                "arguments": request.args_as_dict(),
                            },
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
                            arguments=request.args_as_dict(),
                        ))
                        try:
                            decision = await self._interaction_broker.wait(
                                interaction.interaction_id
                            )
                            if self._repository is not None and expected_version is not None:
                                await self._repository.resolveInteraction(
                                    interaction.interaction_id,
                                    "approved" if bool(
                                        decision.get("approved", decision)
                                        if isinstance(decision, dict)
                                        else decision
                                    ) else "rejected",
                                    decision if isinstance(decision, dict) else {"approved": decision},
                                )
                            approvals[request.tool_call_id] = bool(
                                decision.get("approved", decision)
                                if isinstance(decision, dict)
                                else decision
                            )
                        except asyncio.CancelledError:
                            approvals[request.tool_call_id] = False
                    deferred_history = (
                        final_result.all_messages(),
                        DeferredToolResults(
                            calls=deferred_calls,
                            approvals=approvals,
                        ),
                    )
                emit(AssistantDoneEvent(text=str(final_result.output)))
                self._persistHistory(owner, final_result.all_messages())
                await self._save(owner_type, owner_id, owner, expected_version)
                if self._repository is not None and expected_version is not None:
                    await self._repository.finishRun(run_id, "completed")
                emit(StatusEvent(status="Idle"))
                return str(final_result.output)
            except RunCancelled as cancelled:
                self._persistHistory(owner, cancelled.all_messages())
                await self._save(owner_type, owner_id, owner, expected_version)
                if self._repository is not None and expected_version is not None:
                    await self._repository.finishRun(run_id, "cancelled")
                emit(AssistantDoneEvent(text=""))
                emit(StatusEvent(status="Idle"))
                return "(aborted)"
            except asyncio.CancelledError:
                cancelled_history = (
                    deferred_history[0]
                    if isinstance(deferred_history, tuple)
                    else final_result.all_messages()
                    if final_result is not None
                    else history
                )
                self._persistHistory(owner, cancelled_history)
                await self._save(owner_type, owner_id, owner, expected_version)
                if self._repository is not None and expected_version is not None:
                    await self._repository.finishRun(run_id, "cancelled")
                emit(AssistantDoneEvent(text=""))
                emit(StatusEvent(status="Idle"))
                return "(aborted)"
            except Exception as error:
                # The user message remains recoverable in the existing store;
                # do not fabricate provider details into the conversation.
                if self._repository is not None and expected_version is not None:
                    await self._repository.finishRun(
                        run_id,
                        "failed",
                        error=str(error),
                    )
                raise

    def abort(self, owner_type: str, owner_id: str) -> bool:
        return self._runs.cancel(
            OwnerKey(owner_type=owner_type, owner_id=owner_id)
        )

    async def abortAndWait(
        self,
        owner_type: str,
        owner_id: str,
        timeout: float = 10.0,
    ) -> bool:
        """Cancel a run and wait for history persistence to finish."""
        owner = OwnerKey(owner_type=owner_type, owner_id=owner_id)
        cancelled = self._runs.cancel(owner)
        if not cancelled:
            return False
        return await self._runs.waitForOwner(owner, timeout=timeout)

    def isBusy(self, owner_type: str, owner_id: str) -> bool:
        return self._runs.getOwner(
            OwnerKey(owner_type=owner_type, owner_id=owner_id)
        ) is not None

    async def compactOwner(self, owner_type: str, owner_id: str) -> dict[str, Any]:
        if self._compaction_manager is None:
            raise RuntimeError("Compaction is not configured")
        owner, expected_version = await self._load(owner_type, owner_id)
        if owner is None:
            raise ValueError(f"{owner_type} not found: {owner_id}")
        workspace = getattr(owner, "workspacePath", None) if owner_type == "session" else None
        async with self._runs.hold(
            OwnerKey(owner_type=owner_type, owner_id=owner_id),
            workspace,
            wait=False,
        ):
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

    async def _load(self, owner_type: str, owner_id: str) -> tuple[Any, int | None]:
        if self._repository is not None:
            record = await self._repository.get(owner_type, owner_id)
            if record is None:
                # Transitional CLI/Pet callers may still create an owner
                # through the legacy manager; keep those owners runnable until
                # every entry point uses the repository create path.
                if owner_type == "chat" and self._chats is not None:
                    return self._chats.loadOrGet(owner_id), None
                if owner_type == "session" and self._sessions is not None:
                    return self._sessions.loadOrGet(owner_id), None
                return None, None
            return _RepositoryOwnerView(record), record.version
        if owner_type == "chat":
            return self._chats.loadOrGet(owner_id), 0
        return self._sessions.loadOrGet(owner_id), 0

    async def _save(
        self,
        owner_type: str,
        owner_id: str,
        owner: Any,
        expected_version: int | None,
    ) -> None:
        if self._repository is not None and hasattr(owner, "record"):
            record = owner.record
            record.history = legacyMessagesToHistory(
                owner.conversation.getMessages()
            )
            record.presented_attachment_ids = sorted(
                owner.presentedAttachmentIds
            )
            record.summary = owner.summary.content if owner.summary else ""
            record.compacted_up_to = owner.compactedUpTo
            await self._repository.update(record, expected_version)
            return
        manager = self._chats if owner_type == "chat" else self._sessions
        await asyncio.to_thread(manager.save, owner_id)

    async def _promptWithAttachments(
        self,
        owner: Any,
        user_message: str,
        selected_model: Any,
    ) -> str | list[Any]:
        service = self._attachment_service
        if service is None:
            return user_message
        try:
            attachments = await asyncio.to_thread(service.list, owner.sessionId)
        except Exception:
            return user_message
        bound: set[str] = set()
        for message in owner.conversation.getMessages():
            if isinstance(message, UserMessage):
                bound.update(message.attachmentIds)
        image_attachments = [
            attachment
            for attachment in attachments
            if getattr(attachment, "mime_type", "").startswith("image/")
            and getattr(attachment, "attachment_id", "") not in bound
        ]
        if not image_attachments:
            return user_message

        vision = True
        if self._catalog is not None:
            try:
                vision = bool(
                    self._catalog.resolve(
                        getattr(owner, "modelSelection", None)
                    ).config.capabilities.vision
                )
            except Exception:
                vision = True
        if not vision:
            return (
                user_message
                + f"\n\n[当前模型不支持视觉输入，{len(image_attachments)} 个图片附件未包含在请求中。]"
            )

        content: list[Any] = [
            TextContent(
                content=user_message,
                metadata={
                    "attachment_ids": [
                        attachment.attachment_id for attachment in image_attachments
                    ]
                },
            )
        ]
        for attachment in image_attachments:
            data = await asyncio.to_thread(
                service.loadContent,
                owner.sessionId,
                attachment.attachment_id,
            )
            if data:
                content.append(
                    BinaryContent(
                        data=data,
                        media_type=attachment.mime_type,
                        identifier=attachment.attachment_id,
                    )
                )
        return content

    @staticmethod
    def _persistHistory(owner: Any, history: list[Any]) -> None:
        legacy = historyToLegacyMessages(history)
        # Conversation is still the legacy persistence boundary in this phase.
        owner.conversation._messages = legacy  # noqa: SLF001

    def _resolveModel(self, owner: Any) -> Any:
        if self._model_resolver is not None:
            return self._model_resolver(owner)
        if self._catalog is None:
            raise RuntimeError("A PydanticAI model or ModelCatalog is required")
        context = self._catalog.resolve(getattr(owner, "modelSelection", None))
        config = context.config
        effort = context.options.effort
        reasoning = config.reasoning
        if config.type == "openai":
            settings: dict[str, Any] = {
                "max_tokens": config.max_tokens,
                "parallel_tool_calls": False,
            }
            if self._runtime_config is not None:
                settings["timeout"] = self._runtime_config.modelRequestTimeoutSeconds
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
                "parallel_tool_calls": False,
            }
            if self._runtime_config is not None:
                settings["timeout"] = self._runtime_config.modelRequestTimeoutSeconds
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
            # Proxy env is normalized too (compatibleProxyEnvironment): pydanticai's
            # provider constructs an httpx.AsyncClient here, and an unsupported
            # socks:// ALL_PROXY would otherwise crash it at construction (same
            # failure LLMClient._initClient guards against).
            return buildPydanticModel(config, settings)
        raise RuntimeError(f"Unsupported model type: {config.type}")

    def _usageLimits(self) -> UsageLimits | None:
        if self._runtime_config is None:
            return None
        total = self._runtime_config.maxTotalTokensPerRun or None
        return UsageLimits(
            request_limit=self._runtime_config.maxModelRequestsPerRun,
            tool_calls_limit=self._runtime_config.maxToolCallsPerRun,
            total_tokens_limit=total,
        )
