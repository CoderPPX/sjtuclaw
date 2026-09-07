"""Runtime bridge - singleton runtime accessible from all entry points.

Owns the process-wide singletons (PydanticAI runner, managers, stores) and the
tool registry. Entry points call buildRuntime() once and then use the getters.
"""

from __future__ import annotations

import sys
from typing import Any

from agent.documents.DocumentConfig import loadDocumentConfig
from agent.documents.DocumentParser import DocumentParser
from agent.documents.DocumentPreviewService import DocumentPreviewService
from agent.documents.MultimodalDocumentBackend import LLMMultimodalDocumentBackend
from pathlib import Path
from agent.providers.ModelLoader import loadModelCatalog
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.PydanticCatalogClient import PydanticCatalogClient
from agent.providers.ProxyEnvironment import compatibleProxyEnvironment
from agent.sessions.SessionManager import SessionManager
from agent.chats.ChatManager import ChatManager
from agent.context.ContextBuilder import ContextBuilder
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.context.Summarizer import Summarizer
from agent.context.CompactionManager import CompactionManager
from agent.memory.MemoryStore import MemoryStore
from agent.shell.ShellManager import ShellManager
from agent.integrations.shuiyuan.ShuiyuanConfig import loadShuiyuanConfig
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.integrations.mcp import loadMCPConfig
from agent.integrations.canvas import (
    CanvasClient, loadCanvasConfig,
)
from agent.integrations.sjtu import SjtuConfig, loadSjtuConfig
from agent.integrations.sjtu.JCourseClient import JCourseClient
from agent.integrations.sjtu.JwxtClient import JwxtClient
from agent.integrations.sjtu.IcourseClient import IcourseClient
from agent.integrations.sjtu.MysjtuBridge import MysjtuBridge
from agent.integrations.search import loadSearchConfig, createSearchProvider
from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
from agent.skills.SkillRegistry import SkillRegistry
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.approval.ApprovalManager import ApprovalManager
from agent.ask.AskManager import AskManager
from agent.approval.PermissionsConfig import loadPermissionsConfig
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.DownloadRegistry import DownloadRegistry
from gateway.LocalFileReader import LocalFileReader
from app.runtime.commands import CommandRegistry, PathCompleter, buildSessionCommands
from app.runtime.commands.MemoryCommands import buildMemoryCommands
from app.runtime.commands.TaskCommands import buildTaskCommands
from app.runtime.commands.CompactCommands import buildCompactCommands
from app.runtime.commands.SkillCommands import buildSkillCommands
from app.runtime.commands.ExitCommands import buildExitCommand
from app.runtime.commands.FileCommands import buildFileCommands
from app.runtime.commands.ApprovalCommands import buildApprovalCommands
try:
    from agent.runtime.ConversationRunner import PydanticConversationRunner
except ImportError:  # legacy test environments may not have the new extra yet
    PydanticConversationRunner = None  # type: ignore[assignment,misc]
from agent.runtime.RunRegistry import RunRegistry
from agent.conversations.ConversationRepository import ConversationRepository
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.scheduler.SchedulerManager import SchedulerManager
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.ShuiyuanDeepSearchWorkflow import ShuiyuanDeepSearchWorkflow
from agent.workflows.WorkflowConfig import loadWorkflowConfig
from agent.workflows.RunStore import RunStore
from agent.integrations.mcp.PydanticMCP import buildPydanticMcpToolsets
from agent.skills.SkillUsageTracker import SkillUsageTracker


# ── Global singletons ──────────────────────────────────────────────────────
_session_manager: SessionManager | None = None
_chat_manager: ChatManager | None = None
_memory_store: MemoryStore | None = None
_skill_registry: SkillRegistry | None = None
_workspace_manager: WorkspaceManager | None = None
_shell_manager: ShellManager | None = None
_attachment_store: AttachmentStore | None = None
_attachment_index: AttachmentIndex | None = None
_download_registry: DownloadRegistry | None = None
_preview_service: DocumentPreviewService | None = None
_approval_manager: ApprovalManager | None = None
_scheduler_manager: SchedulerManager | None = None
_context_builder: ContextBuilder | None = None
_runtime_config: RuntimeConfig | None = None
_command_registry: CommandRegistry | None = None
_model_name: str = ""
_model_catalog: ModelCatalog | None = None
_integration_registry: IntegrationRegistry | None = None
_workflow_registry: WorkflowRegistry | None = None
_workflow_run_store: RunStore | None = None
_ask_manager: AskManager | None = None
_interaction_broker: InteractionBroker | None = None
_pydantic_runner: PydanticConversationRunner | None = None
_sjtu_config: SjtuConfig | None = None
_jcourse_client: Any | None = None
_jwxt_client: Any | None = None
_icourse_client: Any | None = None
_mysjtu_browser: Any | None = None
_conversation_repository: ConversationRepository | None = None
_usage_tracker: SkillUsageTracker | None = None


def buildRuntime(interactive: bool = False) -> None:
    """Initialize the Runtime with HTTPX-compatible proxy settings."""
    import os
    worker_count = os.environ.get("WEB_CONCURRENCY", "1")
    try:
        if int(worker_count) > 1:
            raise RuntimeError(
                "SJTUClaw PydanticAI backend requires one process/worker; "
                "owner locks and interaction futures are process-local"
            )
    except ValueError as error:
        raise RuntimeError("WEB_CONCURRENCY must be an integer") from error
    with compatibleProxyEnvironment():
        _buildRuntime(interactive)


def _buildRuntime(interactive: bool = False) -> None:
    """Initialize all runtime components once.

    interactive=True puts the ApprovalManager into CLI mode: write/shell tools
    and autonomous skill use prompt via input() inline (README §8.6). The
    default (False) is web/Gateway mode, where approvals block on the
    /approvals API (README §8.5).
    """
    global _session_manager, _chat_manager, _memory_store, _skill_registry
    global _workspace_manager, _shell_manager, _attachment_store, _attachment_index, _download_registry, _preview_service
    global _approval_manager, _scheduler_manager, _ask_manager
    global _interaction_broker, _pydantic_runner, _conversation_repository
    global _model_name, _model_catalog, _context_builder, _runtime_config, _command_registry
    global _integration_registry, _workflow_registry, _workflow_run_store, _usage_tracker
    global _sjtu_config, _jcourse_client, _jwxt_client, _icourse_client, _mysjtu_browser

    if _pydantic_runner is not None:
        return

    _model_catalog = loadModelCatalog()
    default_context = _model_catalog.resolve()
    config = default_context.config
    _model_name = f"{default_context.selection.provider_id}:{config.model}"
    doc_config = loadDocumentConfig()
    auxiliary_client = PydanticCatalogClient(_model_catalog)
    rc = RuntimeConfig()
    cb = ContextBuilder(rc)
    cb.setImageConfig(doc_config.image)
    _runtime_config = rc
    _context_builder = cb
    te = TokenEstimator()
    summarizer = Summarizer(auxiliary_client)
    cm = CompactionManager(summarizer, te, rc)

    _workspace_manager = WorkspaceManager()
    _shell_manager = ShellManager(rc.shell)
    _attachment_store = AttachmentStore()
    _attachment_index = AttachmentIndex(_attachment_store)
    _multimodal_backend = LLMMultimodalDocumentBackend(
        auxiliary_client, max_tokens=doc_config.vision.max_tokens,
    )
    _document_parser = DocumentParser(doc_config.parse, _multimodal_backend)
    _preview_service = DocumentPreviewService(
        _attachment_index, _document_parser, doc_config.parse,
        Path(doc_config.preview.cache_dir), doc_config.preview.max_workers,
    )
    _download_registry = DownloadRegistry()
    _permissions_config = loadPermissionsConfig()
    _approval_manager = ApprovalManager(permissions_config=_permissions_config)
    # interactive=True (CLI): approvals prompt inline via input().
    # interactive=False (web/Gateway): approvals block on the /approvals API.
    _approval_manager.interactive = interactive
    _ask_manager = AskManager()
    # Same interactive flag: CLI prompts the question inline via input();
    # web/Gateway leaves the ask pending and blocks on the /asks API.
    _ask_manager.interactive = interactive

    _integration_registry = IntegrationRegistry()
    _workflow_registry = WorkflowRegistry()
    _workflow_run_store = RunStore()
    _skill_registry = SkillRegistry()
    cb.setSkillRegistry(_skill_registry)

    # Shuiyuan (Discourse) integration.  The manifest keeps the client/config
    # closure local while making activation discoverable to future integrations.
    _shuiyuan_config = loadShuiyuanConfig()
    _shuiyuan_client = ShuiyuanClient(_shuiyuan_config) if _shuiyuan_config.hasApiKey else None
    def _registerShuiyuan(_toolsets: Any) -> str:
        assert _shuiyuan_client is not None
        assert _workflow_registry is not None
        _workflow_registry.register(ShuiyuanDeepSearchWorkflow(
            _shuiyuan_client, auxiliary_client, loadWorkflowConfig()
        ).spec())
        return "Shuiyuan typed tools and shuiyuan_deepsearch workflow ready"
    _integration_registry.register(IntegrationManifest(
        name="shuiyuan",
        capabilities=frozenset({"shuiyuan.read", "shuiyuan.write"}),
        enabled=lambda: _shuiyuan_client is not None,
        register_tools=_registerShuiyuan,
    ))
    # MCP toolsets are owned by PydanticAI. Connections are lazy and are
    # attached to each new runner rather than discovered through the legacy
    # PydanticAI owns MCP toolsets and their lazy connections.
    _mcp_servers = loadMCPConfig()
    _pydantic_mcp_toolsets = buildPydanticMcpToolsets(_mcp_servers)

    # Canvas LMS tools - register if config/canvas.json has a token. Read-only
    # tools list/fetch academic data and may be exposed in Chat; write tools
    # either land files in the session workspace or submit to Canvas, so they
    # remain Session-only through the runner's owner-context allow-list.
    _canvas_config = loadCanvasConfig()
    _canvas_client = CanvasClient(_canvas_config.base_url, _canvas_config.token) if _canvas_config.hasToken else None
    def _registerCanvas(_toolsets: Any) -> str:
        assert _canvas_client is not None
        # Canvas functions are registered as typed PydanticAI tools below;
        # this manifest remains only as an activation/status surface.
        return f"Canvas typed tools ready (upload_strategy={CanvasClient.UPLOAD_STRATEGY})"
    _integration_registry.register(IntegrationManifest(
        name="canvas",
        capabilities=frozenset({"canvas.read", "canvas.write"}),
        enabled=lambda: _canvas_client is not None,
        register_tools=_registerCanvas,
    ))

    # SJTU integrations (course.sjtu.plus / 教务 / MOOC) - read-only. Each
    # site is enabled when its credentials exist in config/sjtu.json; this
    # manifest is only an activation/status surface (typed tools are
    # assembled per-run in the runner via buildAsyncSjtuToolsets).
    _sjtu_config = loadSjtuConfig()
    _jcourse_client = (
        JCourseClient(_sjtu_config.jcourse.api_key, _sjtu_config.jcourse.base_url)
        if _sjtu_config.hasJCourse
        else None
    )
    _jwxt_client = (
        JwxtClient(_sjtu_config.jwxt.cookies, _sjtu_config.jwxt.base_url)
        if _sjtu_config.hasJwxt
        else None
    )
    _icourse_client = (
        IcourseClient(_sjtu_config.icourse.cookies)
        if _sjtu_config.hasIcourse
        else None
    )
    _mysjtu_browser = MysjtuBridge() if _sjtu_config.hasMysjtu else None

    def _registerSjtu(_toolsets: Any) -> str:
        # SJTU functions are registered as typed PydanticAI tools per-run;
        # this manifest remains only as an activation/status surface.
        return "SJTU typed tools ready"

    _integration_registry.register(IntegrationManifest(
        name="sjtu",
        capabilities=frozenset({"sjtu.read"}),
        enabled=lambda: any(
            _client is not None
            for _client in (_jcourse_client, _jwxt_client, _icourse_client, _mysjtu_browser)
        ),
        register_tools=_registerSjtu,
    ))

    # Web search - one provider (tavily today) behind the SearchProvider
    # interface, enabled when config/search.json has an api_key. The runner
    # exposes web_search eagerly in Chat and deferred-loading in Session.
    _search_config = loadSearchConfig()
    _web_search_client = (
        createSearchProvider(_search_config) if _search_config.hasKey else None
    )

    def _registerSearch(_toolsets: Any) -> str:
        assert _web_search_client is not None
        return f"web_search ready (provider={_search_config.provider})"

    _integration_registry.register(IntegrationManifest(
        name="web_search",
        capabilities=frozenset({"web.read"}),
        enabled=lambda: _web_search_client is not None,
        register_tools=_registerSearch,
    ))

    activation = _integration_registry.activateAll(None)
    if _shuiyuan_client is None:
        print("[runtime] Shuiyuan API key not configured; run 'python -m app.shuiyuan' to set up.")
    if _canvas_client is None:
        print(
            "[runtime] Canvas token not configured; set 'token' in config/canvas.json",
            file=sys.stderr,
        )
    if not _sjtu_config.hasAny:
        print(
            "[runtime] SJTU integrations not configured; open 设置→认证 (desktop) to set up credentials.",
            file=sys.stderr,
        )
    if _web_search_client is None:
        print(
            "[runtime] web_search not configured; set 'api_key' in config/search.json",
            file=sys.stderr,
        )
    for _name, _message in activation.items():
        if _message:
            print(f"[runtime] {_message}", file=sys.stderr)

    _conversation_repository = ConversationRepository()
    _conversation_repository.initializeSync()
    _conversation_repository.abandonRunningSync()
    _conversation_repository.migrateLegacyTreeSync(
        Path("data/sessions"),
        Path("data/chats"),
    )

    _session_manager = SessionManager(
        model_selection_factory=lambda: _model_catalog.defaultSelection,
        repository=_conversation_repository,
    )
    _chat_manager = ChatManager(
        model_selection_factory=lambda: _model_catalog.defaultSelection,
        repository=_conversation_repository,
    )
    _memory_store = MemoryStore()

    if PydanticConversationRunner is None:
        raise RuntimeError(
            "pydantic-ai-slim is required to build the PydanticAI backend"
        )
    _interaction_broker = InteractionBroker()
    _pydantic_runner = PydanticConversationRunner(
        session_manager=_session_manager,
        chat_manager=_chat_manager,
        context_builder=cb,
        model_catalog=_model_catalog,
        run_registry=RunRegistry(rc.maxConcurrentRuns),
        permission_policy=PermissionPolicy(
            _permissions_config,
            session_allow=_approval_manager.sessionAllowRules,
            session_deny=_approval_manager.sessionDenyRules,
        ),
        interaction_broker=_interaction_broker,
        repository=_conversation_repository,
        workspace_manager=_workspace_manager,
        shell_manager=_shell_manager,
        attachment_service=_attachment_index,
        document_parser=_document_parser,
        download_registry=_download_registry,
        mcp_toolsets=_pydantic_mcp_toolsets,
        skill_registry=_skill_registry,
        workflow_registry=_workflow_registry,
        workflow_run_store=_workflow_run_store,
        canvas_client=_canvas_client,
        auxiliary_llm=auxiliary_client,
        shuiyuan_client=_shuiyuan_client,
        jcourse_client=_jcourse_client,
        jwxt_client=_jwxt_client,
        icourse_client=_icourse_client,
        mysjtu_browser=_mysjtu_browser,
        web_search_client=_web_search_client,
        runtime_config=rc,
    )

    _usage_tracker = SkillUsageTracker()

    _scheduler_manager = SchedulerManager(
        None,
        _session_manager,
        chat_manager=_chat_manager,
        conversation_runner=_pydantic_runner,
    )
    _scheduler_manager.start()
    # Cascade session-scoped data on session delete (attachments, shells,
    # approvals, skill-usage, scheduler tasks) - README §2.5 lifecycle.
    _session_manager.registerSessionCleaner(_attachment_index)
    _session_manager.registerSessionCleaner(_shell_manager)
    _session_manager.registerSessionCleaner(_approval_manager)
    _session_manager.registerSessionCleaner(_ask_manager)
    _session_manager.registerSessionCleaner(_usage_tracker)
    _session_manager.registerSessionCleaner(_scheduler_manager)
    # Chat has no workspace, shell, or skill state. Attachments, approvals, and
    # Chat-owned scheduled tasks are the owner-scoped stores it can create.
    _chat_manager.registerChatCleaner(_attachment_index)
    _chat_manager.registerChatCleaner(_approval_manager)
    _chat_manager.registerChatCleaner(_scheduler_manager)

    # Slash Command framework (Runtime-owned). PathCompleter is backed by the
    # Gateway's LocalDirectoryLister (server-side FS access only). Commands are
    # registered here; frontends fetch/dispatch via the /commands Gateway RPC.
    # LocalDirectoryLister is imported locally (not at module top) to avoid a
    # load cycle: LocalFilesystemAccessor imports app.runtime.commands.DirectoryLister,
    # which would re-enter this module during a fresh import of the gateway class.
    from gateway.LocalFilesystemAccessor import LocalDirectoryLister
    import os
    home_dir = os.path.expanduser("~")
    cwd = os.getcwd()
    path_completer = PathCompleter(LocalDirectoryLister(), home_dir, cwd)  # dirs-only for --workspace
    file_path_completer = PathCompleter(LocalDirectoryLister(), home_dir, cwd, dirs_only=False)  # files for /file
    file_reader = LocalFileReader()
    # Let ContextBuilder list + inline the session's attachments (AttachmentService).
    cb.setAttachmentService(_attachment_index)
    _command_registry = CommandRegistry()
    from app.runtime.commands.Completer import SessionNameCompleter
    session_completer = SessionNameCompleter(_session_manager)
    _command_registry.registerAll(buildSessionCommands(path_completer, session_completer))
    _command_registry.registerAll(buildMemoryCommands(_memory_store))
    _command_registry.registerAll(buildTaskCommands(_scheduler_manager))
    _command_registry.registerAll(buildCompactCommands(
        _session_manager,
        cm,
        chat_manager=_chat_manager,
        conversation_runner=_pydantic_runner,
    ))
    _command_registry.registerAll(buildSkillCommands(_skill_registry, _usage_tracker))
    _command_registry.registerAll(buildExitCommand())
    _command_registry.registerAll(buildFileCommands(file_reader, _attachment_index, file_path_completer))
    _command_registry.registerAll(buildApprovalCommands())

    # Commands that have UI alternatives in the WebGUI — disabled from the
    # slash-command popup (still dispatchable via the Gateway API).
    _HIDDEN_COMMANDS = {"approval", "session new", "session rename", "session delete",
                         "session switch", "session list"}
    for cmd in _command_registry._commands:
        if cmd.name in _HIDDEN_COMMANDS:
            cmd.hidden = True


def getSessionManager() -> SessionManager:
    assert _session_manager is not None
    return _session_manager

def getChatManager() -> ChatManager:
    assert _chat_manager is not None
    return _chat_manager

def getMemoryStore() -> MemoryStore:
    assert _memory_store is not None
    return _memory_store

def getSkillRegistry() -> SkillRegistry:
    assert _skill_registry is not None
    return _skill_registry

def getWorkspaceManager() -> WorkspaceManager:
    assert _workspace_manager is not None
    return _workspace_manager

def getShellManager() -> ShellManager:
    assert _shell_manager is not None
    return _shell_manager

def getAttachmentStore() -> AttachmentStore:
    assert _attachment_store is not None
    return _attachment_store

def getAttachmentIndex() -> AttachmentIndex:
    assert _attachment_index is not None
    return _attachment_index

def getDownloadRegistry() -> DownloadRegistry:
    assert _download_registry is not None
    return _download_registry

def getPreviewService() -> DocumentPreviewService:
    assert _preview_service is not None
    return _preview_service

def getApprovalManager() -> ApprovalManager:
    assert _approval_manager is not None
    return _approval_manager

def getAskManager() -> AskManager:
    assert _ask_manager is not None
    return _ask_manager

def getInteractionBroker() -> InteractionBroker:
    assert _interaction_broker is not None
    return _interaction_broker

def getPydanticRunner() -> PydanticConversationRunner:
    assert _pydantic_runner is not None
    return _pydantic_runner

def getConversationRepository() -> ConversationRepository:
    assert _conversation_repository is not None
    return _conversation_repository

def getSchedulerManager() -> SchedulerManager:
    assert _scheduler_manager is not None
    return _scheduler_manager

def getCommandRegistry() -> CommandRegistry:
    assert _command_registry is not None
    return _command_registry

def getModelName() -> str:
    return _model_name

def getModelCatalog() -> ModelCatalog:
    assert _model_catalog is not None
    return _model_catalog

def reloadModels() -> str:
    """Re-read config/models.json and atomically swap the catalog snapshot.

    Called by the config router after the user changes the default model.
    Returns the new model display name (or empty string on failure).
    """
    global _model_name
    if _model_catalog is None:
        return ""
    try:
        _model_catalog.reload()
        context = _model_catalog.resolve()
        _model_name = f"{context.selection.provider_id}:{context.config.model}"
        return _model_name
    except Exception:
        return _model_name

def reloadShell() -> str:
    """Re-read config/runtime.json and re-resolve the active shell.

    Called by the config router after the user changes the ``shell`` field.
    Returns the resolved shell display name (or empty string on failure).
    Existing per-session shells are reset by ShellManager.setShell since env
    files are not portable across shell families.
    """
    if _shell_manager is None:
        return ""
    try:
        getRuntimeConfig().reload()
        return getShellManager().setShell(getRuntimeConfig().shell)
    except Exception:
        return getShellManager().configuredShell()

#: Desktop shell registers its embedded-login-window opener here (set after
#: buildRuntime, so AuthRouter resolves it lazily at request time). The
#: callback receives the site id and must marshal itself to the Qt main
#: thread (PyQt signal emit is thread-safe for that).
_sjtu_login_opener: Any = None

def setSjtuLoginOpener(callback: Any) -> None:
    """Register the desktop login-window opener (late-bound, desktop only)."""
    global _sjtu_login_opener
    _sjtu_login_opener = callback

def getSjtuLoginOpener() -> Any:
    """Return the registered opener, or None (webserver-only mode)."""
    return _sjtu_login_opener

def reloadSjtu() -> str:
    """Re-read config/sjtu.json and swap the SJTU integration clients live.

    Called after Settings->认证 persists credentials (jcourse key via the
    gateway, or browser-captured cookies from the desktop shell). Without
    this the running runner keeps the startup-time None clients and the SJTU
    tools stay invisible until a process restart. Returns a status string
    (or empty on failure).
    """
    global _sjtu_config, _jcourse_client, _jwxt_client, _icourse_client, _mysjtu_browser
    try:
        config = loadSjtuConfig()
        new_jcourse = (
            JCourseClient(config.jcourse.api_key, config.jcourse.base_url)
            if config.hasJCourse else None
        )
        new_jwxt = (
            JwxtClient(config.jwxt.cookies, config.jwxt.base_url)
            if config.hasJwxt else None
        )
        new_icourse = (
            IcourseClient(config.icourse.cookies)
            if config.hasIcourse else None
        )
        new_mysjtu = MysjtuBridge() if config.hasMysjtu else None
        for _old in (_jcourse_client, _jwxt_client, _icourse_client):
            if _old is not None:
                try:
                    _old.close()
                except Exception:
                    pass
        _sjtu_config = config
        _jcourse_client = new_jcourse
        _jwxt_client = new_jwxt
        _icourse_client = new_icourse
        _mysjtu_browser = new_mysjtu
        if _pydantic_runner is not None:
            _pydantic_runner.updateSjtuClients(
                jcourse_client=new_jcourse,
                jwxt_client=new_jwxt,
                icourse_client=new_icourse,
                mysjtu_browser=new_mysjtu,
            )
        return (
            f"SJTU reloaded (jcourse={config.hasJCourse}, "
            f"jwxt={config.hasJwxt}, icourse={config.hasIcourse})"
        )
    except Exception:
        return ""


def getIntegrationRegistry() -> IntegrationRegistry:
    assert _integration_registry is not None
    return _integration_registry

def getWorkflowRegistry() -> WorkflowRegistry:
    assert _workflow_registry is not None
    return _workflow_registry

def getWorkflowRunStore() -> RunStore:
    assert _workflow_run_store is not None
    return _workflow_run_store

def getContextBuilder() -> ContextBuilder:
    assert _context_builder is not None
    return _context_builder

def getRuntimeConfig() -> RuntimeConfig:
    assert _runtime_config is not None
    return _runtime_config


def buildGatewayApp(session_manager: SessionManager, agent_runtime=None):
    """Build the Gateway FastAPI app wired with all Runtime singletons.

    Single source of dependency-wiring for both entry points (webserver,
    desktop). ``agent_runtime`` is retained only as a compatibility argument;
    chat execution is owned by the PydanticAI runner.
    """
    from gateway.GatewayServer import createGatewayApp
    from app.runtime.commands.IntentExecutor import IntentExecutor
    return createGatewayApp(
        session_manager, agent_runtime,
        getAttachmentStore(), getAttachmentIndex(),
        context_builder=getContextBuilder(),
        runtime_config=getRuntimeConfig(),
        model_reloader=reloadModels,
        model_catalog=getModelCatalog(),
        shell_reloader=reloadShell,
        sjtu_reloader=reloadSjtu,
        sjtu_login_opener=getSjtuLoginOpener,
        workspace_manager=getWorkspaceManager(),
        download_registry=getDownloadRegistry(),
        approval_manager=getApprovalManager(),
        ask_manager=getAskManager(),
        command_registry=getCommandRegistry(),
        intent_executor=IntentExecutor(session_manager, getChatManager(), approval_manager=getApprovalManager()),
        scheduler_manager=getSchedulerManager(),
        preview_service=getPreviewService(),
        skill_registry=getSkillRegistry(),
        chat_manager=getChatManager(),
        workflow_registry=getWorkflowRegistry(),
        workflow_run_store=getWorkflowRunStore(),
        pydantic_runner=getPydanticRunner(),
        interaction_broker=getInteractionBroker(),
        conversation_repository=getConversationRepository(),
    )
