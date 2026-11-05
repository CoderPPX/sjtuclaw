"""Runtime bridge - singleton runtime accessible from all entry points.

Owns the process-wide singletons (PydanticAI runner, repository, services) and optional integrations. Entry points call buildRuntime() once and then use the getters.
"""

from __future__ import annotations

import sys
from typing import Any

from pathlib import Path
from agent.providers.ModelLoader import loadModelCatalog
from agent.providers.ModelCatalog import ModelCatalog
from agent.providers.PydanticCatalogClient import PydanticCatalogClient
from agent.conversations.ConversationService import ConversationService
from agent.context.ContextBuilder import ContextBuilder
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.context.Summarizer import Summarizer
from agent.context.CompactionManager import CompactionManager
from agent.memory.MemoryStore import MemoryStore
from agent.shell.CommandExecutor import CommandExecutor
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
from agent.integrations.comfyui import loadComfyUIConfig
from agent.integrations.comfyui.ComfyUIClient import ComfyUIClient
from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
from agent.skills.SkillRegistry import SkillRegistry
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.approval.PermissionRules import PermissionRules
from agent.approval.PermissionsConfig import loadPermissionsConfig
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.DownloadRegistry import DownloadRegistry
from gateway.LocalFileReader import LocalFileReader
from app.runtime.commands import CommandRegistry, PathCompleter
from app.runtime.commands.MemoryCommands import buildMemoryCommands
from app.runtime.commands.TaskCommands import buildTaskCommands
from app.runtime.commands.CompactCommands import buildCompactCommands
from app.runtime.commands.SkillCommands import buildSkillCommands
from app.runtime.commands.FileCommands import buildFileCommands
from app.runtime.commands.ApprovalCommands import buildApprovalCommands
from agent.runtime.ConversationRunner import PydanticConversationRunner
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


# ── Global singletons ──────────────────────────────────────────────────────
_session_manager: ConversationService | None = None
_chat_manager: ConversationService | None = None
_memory_store: MemoryStore | None = None
_skill_registry: SkillRegistry | None = None
_workspace_manager: WorkspaceManager | None = None
_command_executor: CommandExecutor | None = None
_attachment_store: AttachmentStore | None = None
_attachment_index: AttachmentIndex | None = None
_download_registry: DownloadRegistry | None = None
_permission_rules: PermissionRules | None = None
_scheduler_manager: SchedulerManager | None = None
_context_builder: ContextBuilder | None = None
_runtime_config: RuntimeConfig | None = None
_command_registry: CommandRegistry | None = None
_model_name: str = ""
_model_catalog: ModelCatalog | None = None
_integration_registry: IntegrationRegistry | None = None
_workflow_registry: WorkflowRegistry | None = None
_workflow_run_store: RunStore | None = None
_interaction_broker: InteractionBroker | None = None
_pydantic_runner: PydanticConversationRunner | None = None
_shuiyuan_client: ShuiyuanClient | None = None
_auxiliary_client: PydanticCatalogClient | None = None
_sjtu_config: SjtuConfig | None = None
_jcourse_client: Any | None = None
_jwxt_client: Any | None = None
_icourse_client: Any | None = None
_mysjtu_browser: Any | None = None
_conversation_repository: ConversationRepository | None = None


def buildRuntime() -> None:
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
    hardenPrivateFiles()
    _buildRuntime()
    # The database (and its WAL/SHM sidecars) is created by the build above, so
    # a first run needs a second pass; before it there was no file to chmod.
    hardenPrivateFiles()


#: Files the app treats as secret. They are created 0600 by atomicWriteJson, but
#: a config file edited by hand (or written before this helper) can be 0644.
_PRIVATE_FILES = (
    "config/sjtu.json",
    "config/canvas.json",
    "config/shuiyuan.json",
    "config/feishu.json",
    "config/finance_secrets.json",
    "config/models.json",
    "data/sjtuclaw.db",
    "data/sjtuclaw.db-wal",
    "data/sjtuclaw.db-shm",
)


def hardenPrivateFiles() -> None:
    from agent.persistence import restrictPrivate
    for name in _PRIVATE_FILES:
        restrictPrivate(Path(name))


def _buildRuntime() -> None:
    """Initialize the single native backend and optional integrations once."""
    global _session_manager, _chat_manager, _memory_store, _skill_registry
    global _workspace_manager, _command_executor, _attachment_store, _attachment_index, _download_registry
    global _permission_rules, _scheduler_manager
    global _interaction_broker, _pydantic_runner, _conversation_repository
    global _model_name, _model_catalog, _context_builder, _runtime_config, _command_registry
    global _integration_registry, _workflow_registry, _workflow_run_store
    global _sjtu_config, _jcourse_client, _jwxt_client, _icourse_client, _mysjtu_browser
    global _shuiyuan_client, _auxiliary_client

    if _pydantic_runner is not None:
        return

    from app.runtime.BootstrapConfig import ensureDefaultConfigs
    ensureDefaultConfigs()
    _model_catalog = loadModelCatalog()
    selection = _model_catalog.defaultSelection
    _model_name = f"{selection.provider_id}:{selection.model_name}" if selection else ""
    auxiliary_client = PydanticCatalogClient(_model_catalog)
    _auxiliary_client = auxiliary_client
    rc = RuntimeConfig()
    cb = ContextBuilder(rc)
    _runtime_config = rc
    _context_builder = cb
    te = TokenEstimator()
    summarizer = Summarizer(auxiliary_client)
    cm = CompactionManager(summarizer, te, rc, _model_catalog)

    _workspace_manager = WorkspaceManager()
    _command_executor = CommandExecutor()
    _attachment_store = AttachmentStore()
    _attachment_index = AttachmentIndex(_attachment_store)
    _download_registry = DownloadRegistry()
    _permissions_config = loadPermissionsConfig()
    _permission_rules = PermissionRules(_permissions_config)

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

    # ComfyUI image generation - enabled when config/comfyui.json binds at
    # least one workflow template (API-format JSON + binding manifest).
    # Client construction never touches the network; connections happen per
    # generate_image call.
    _comfyui_config = loadComfyUIConfig()
    _comfyui_client = (
        ComfyUIClient(_comfyui_config) if _comfyui_config is not None else None
    )

    def _registerComfyui(_toolsets: Any) -> str:
        assert _comfyui_client is not None
        return (
            f"comfyui ready ({len(_comfyui_config.templates)} template(s): "
            f"{sorted(_comfyui_config.templates)})"
        )

    _integration_registry.register(IntegrationManifest(
        name="comfyui",
        capabilities=frozenset({"comfyui.generate"}),
        enabled=lambda: _comfyui_client is not None,
        register_tools=_registerComfyui,
    ))

    activation = _integration_registry.activateAll(None)
    if _shuiyuan_client is None:
        print("[runtime] Shuiyuan is not configured; sign in from Settings -> Accounts.")
    if _canvas_client is None:
        print(
            "[runtime] Canvas token not configured; set 'token' in config/canvas.json",
            file=sys.stderr,
        )
    if not _sjtu_config.hasAny:
        print(
            "[runtime] SJTU integrations not configured; open Settings -> Accounts to set up credentials.",
            file=sys.stderr,
        )
    if _web_search_client is None:
        print(
            "[runtime] web_search not configured; set 'api_key' in config/search.json",
            file=sys.stderr,
        )
    if _comfyui_client is None:
        print(
            "[runtime] comfyui not configured; add templates to config/comfyui.json "
            "(see config/comfyui.example.json)",
            file=sys.stderr,
        )
    for _name, _message in activation.items():
        if _message:
            print(f"[runtime] {_message}", file=sys.stderr)

    _conversation_repository = ConversationRepository()
    _conversation_repository.initializeSync()
    # Crash recovery only: a run older than the longest a turn may take cannot
    # belong to any live process, including a second one on this data directory.
    _runTimeout = _runtime_config.agentRunTimeoutSeconds
    _conversation_repository.abandonRunningSync(
        olderThanSeconds=(_runTimeout if _runTimeout > 0 else 86400) + 300,
    )
    _conversation_repository.migrateLegacyTreeSync(
        Path("data/sessions"),
        Path("data/chats"),
    )

    _session_manager = ConversationService(
        _conversation_repository, "session",
        model_selection_factory=lambda: _model_catalog.defaultSelection,
    )
    _chat_manager = ConversationService(
        _conversation_repository, "chat",
        model_selection_factory=lambda: _model_catalog.defaultSelection,
    )
    _memory_store = MemoryStore()

    _interaction_broker = InteractionBroker()
    _pydantic_runner = PydanticConversationRunner(
        context_builder=cb,
        model_catalog=_model_catalog,
        run_registry=RunRegistry(rc.maxConcurrentRuns),
        permission_policy=PermissionPolicy(
            _permissions_config,
            session_allow=_permission_rules.session_allow,
            session_deny=_permission_rules.session_deny,
        ),
        interaction_broker=_interaction_broker,
        repository=_conversation_repository,
        workspace_manager=_workspace_manager,
        command_executor=_command_executor,
        attachment_service=_attachment_index,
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
        comfyui_client=_comfyui_client,
        runtime_config=rc,
        compaction_manager=cm,
    )

    _scheduler_manager = SchedulerManager(
        _pydantic_runner,
        _session_manager,
        chat_manager=_chat_manager,
    )
    # Cascade session-scoped data on session delete (attachments, shells,
    # approvals, skill-usage, scheduler tasks) - README §2.5 lifecycle.
    _session_manager.registerCleaner(_attachment_index)
    _session_manager.registerCleaner(_scheduler_manager)
    # Chat has no workspace, shell, or skill state. Attachments, approvals, and
    # Chat-owned scheduled tasks are the owner-scoped stores it can create.
    _chat_manager.registerCleaner(_attachment_index)
    _chat_manager.registerCleaner(_scheduler_manager)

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
    file_path_completer = PathCompleter(LocalDirectoryLister(), home_dir, cwd, dirs_only=False)  # files for /file
    file_reader = LocalFileReader()
    # Let ContextBuilder list + inline the session's attachments (AttachmentService).
    cb.setAttachmentService(_attachment_index)
    _command_registry = CommandRegistry()
    _command_registry.registerAll(buildMemoryCommands(_memory_store))
    _command_registry.registerAll(buildTaskCommands(_scheduler_manager))
    _command_registry.registerAll(buildCompactCommands(
        conversation_runner=_pydantic_runner,
        scheduler_manager=_scheduler_manager,
    ))
    _command_registry.registerAll(buildSkillCommands(_skill_registry, _conversation_repository))
    _command_registry.registerAll(buildFileCommands(file_reader, _attachment_index, file_path_completer))
    _command_registry.registerAll(buildApprovalCommands())

    # Commands that have UI alternatives in the WebGUI — disabled from the
    # slash-command popup (still dispatchable via the Gateway API).
    _HIDDEN_COMMANDS = {"approval"}
    for cmd in _command_registry._commands:
        if cmd.name in _HIDDEN_COMMANDS:
            cmd.hidden = True


def getSessionService() -> ConversationService:
    assert _session_manager is not None
    return _session_manager

def getChatService() -> ConversationService:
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


def getAttachmentStore() -> AttachmentStore:
    assert _attachment_store is not None
    return _attachment_store

def getAttachmentIndex() -> AttachmentIndex:
    assert _attachment_index is not None
    return _attachment_index

def getDownloadRegistry() -> DownloadRegistry:
    assert _download_registry is not None
    return _download_registry

def getPermissionRules() -> PermissionRules:
    assert _permission_rules is not None
    return _permission_rules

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
        selection = _model_catalog.defaultSelection
        _model_name = f"{selection.provider_id}:{selection.model_name}" if selection else ""
        return _model_name
    except Exception:
        return _model_name

#: Desktop shell registers its embedded-login-window opener here (set after
#: buildRuntime, so AuthRouter resolves it lazily at request time). The
#: callback receives the site id and must marshal itself to the Qt main
#: thread (PyQt signal emit is thread-safe for that).
_sjtu_login_opener: Any = None
_sjtu_login_closer: Any = None

def setSjtuLoginOpener(callback: Any) -> None:
    """Register the desktop login-window opener (late-bound, desktop only)."""
    global _sjtu_login_opener
    _sjtu_login_opener = callback

def getSjtuLoginOpener() -> Any:
    """Return the registered opener, or None (webserver-only mode)."""
    return _sjtu_login_opener

def setSjtuLoginCloser(callback: Any) -> None:
    global _sjtu_login_closer
    _sjtu_login_closer = callback

def getSjtuLoginCloser() -> Any:
    return _sjtu_login_closer

#: The desktop shell registers this so a language chosen in the web Settings
#: can rebuild its native tray menu; a plain browser session has none.
_locale_listener: Any = None

def setLocaleListener(callback: Any) -> None:
    """Register the desktop locale-change listener (late-bound, desktop only)."""
    global _locale_listener
    _locale_listener = callback

def notifyLocaleChanged() -> None:
    """Tell the desktop shell its persisted locale changed. Never raises."""
    if _locale_listener is None:
        return
    try:
        _locale_listener()
    except Exception:
        pass

def reloadShuiyuan() -> None:
    """Prepare everything before publishing new clients; failures remain visible."""
    global _shuiyuan_client
    if _pydantic_runner is None or _workflow_registry is None or _auxiliary_client is None:
        raise RuntimeError("Runtime is not initialized")
    config = loadShuiyuanConfig()
    if not config.hasApiKey:
        raise ValueError("Shuiyuan authorization is missing")
    client = ShuiyuanClient(config)
    spec = ShuiyuanDeepSearchWorkflow(client, _auxiliary_client, loadWorkflowConfig()).spec()
    # Validation and any configuration I/O happen before the live state changes.
    candidate = WorkflowRegistry()
    candidate.register(spec)
    if _integration_registry is not None and _integration_registry.get("shuiyuan") is None:
        raise RuntimeError("Shuiyuan integration is not registered")
    _pydantic_runner.updateShuiyuanClient(client, spec)
    _shuiyuan_client = client
    if _integration_registry is not None:
        _integration_registry.setActive("shuiyuan", True)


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


def buildGatewayApp(session_manager: ConversationService):
    """Wire the same repository/runner into browser and desktop entry points."""
    from gateway.GatewayServer import createGatewayApp
    from app.runtime.commands.IntentExecutor import IntentExecutor
    return createGatewayApp(
        session_manager,
        getAttachmentStore(), getAttachmentIndex(),
        context_builder=getContextBuilder(),
        runtime_config=getRuntimeConfig(),
        model_reloader=reloadModels,
        model_catalog=getModelCatalog(),
        sjtu_reloader=reloadSjtu,
        shuiyuan_reloader=reloadShuiyuan,
        sjtu_login_opener=getSjtuLoginOpener,
        sjtu_login_closer=getSjtuLoginCloser,
        workspace_manager=getWorkspaceManager(),
        download_registry=getDownloadRegistry(),
        permission_rules=getPermissionRules(),
        command_registry=getCommandRegistry(),
        intent_executor=IntentExecutor(session_manager, getChatService(), permission_rules=getPermissionRules()),
        scheduler_manager=getSchedulerManager(),
        skill_registry=getSkillRegistry(),
        chat_manager=getChatService(),
        workflow_registry=getWorkflowRegistry(),
        workflow_run_store=getWorkflowRunStore(),
        pydantic_runner=getPydanticRunner(),
        interaction_broker=getInteractionBroker(),
        conversation_repository=getConversationRepository(),
    )
