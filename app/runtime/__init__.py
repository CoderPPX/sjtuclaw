"""Runtime bridge - singleton runtime accessible from all entry points.

Owns the process-wide singletons (AgentRuntime, managers, stores) and the
tool registry. Entry points (webserver, future UIs) call buildRuntime() once
then use the getters.
"""

from __future__ import annotations

import sys

from agent.documents.DocumentConfig import loadDocumentConfig
from agent.documents.DocumentParser import DocumentParser
from agent.documents.DocumentPreviewService import DocumentPreviewService
from agent.documents.MultimodalDocumentBackend import LLMMultimodalDocumentBackend
from pathlib import Path
from agent.providers.ModelLoader import loadModelCatalog
from agent.providers.ModelCatalog import CatalogLLMClient, ModelCatalog
from agent.providers.ProxyEnvironment import compatibleProxyEnvironment
from agent.sessions.SessionManager import SessionManager
from agent.chats.ChatManager import ChatManager
from agent.context.ContextBuilder import ContextBuilder
from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.TokenEstimator import TokenEstimator
from agent.context.Summarizer import Summarizer
from agent.context.CompactionManager import CompactionManager
from agent.memory.MemoryStore import MemoryStore
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.ToolExecutor import ToolExecutor
from agent.tools.Tool import Tool
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.tools.WorkspaceTools import (
    CopyAttachmentTool,
    CreateFileTool,
    CurrentTimeTool,
    DownloadTool,
    EditFileTool,
    GetWorkspaceTool,
    ListDirTool,
    NewShellTool,
    OverwriteFileTool,
    ReadAttachmentTool,
    ReadFileTool,
    RunCommandTool,
    SearchFileTool,
    ShellManager,
)
from agent.tools.SkillTools import SelectSkillTool
from agent.tools.SkillResourceTools import ReadSkillResourceTool, RunSkillScriptTool
from agent.integrations.shuiyuan.ShuiyuanConfig import loadShuiyuanConfig
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.integrations.mcp import loadMCPConfig, MCPClient, MCPToolAdapter
from agent.integrations.canvas import (
    CanvasClient, loadCanvasConfig,
    ListCoursesTool, ListAssignmentsTool, GetAssignmentDetailTool,
    ExtractAssignmentLinksTool, ListAnnouncementsTool, ListQuizzesTool,
    GetTodoTool, ListFilesTool, GetCourseUpdatesTool, DownloadFileTool,
    UploadSubmissionFileTool, SubmitAssignmentTool,
)
from agent.integrations.web import PublicWebClient, SearchWebTool, ReadWebPageTool
from agent.integrations.shuiyuan.ShuiyuanTools import (
    CheckShuiyuanRepliesTool,
    CreateShuiyuanTopicTool,
    GetShuiyuanUserTool,
    LikeShuiyuanPostTool,
    ReactShuiyuanPostTool,
    ReadShuiyuanPostsTool,
    ReadShuiyuanTopicTool,
    ReplyShuiyuanTool,
    SearchShuiyuanTool,
)
from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
from agent.skills.SkillRegistry import SkillRegistry
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.approval.ApprovalManager import ApprovalManager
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
from agent.runtime.AgentRuntime import AgentRuntime
from agent.scheduler.SchedulerManager import SchedulerManager
from agent.tools.WorkflowTools import RunWorkflowTool
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.ShuiyuanDeepSearchWorkflow import ShuiyuanDeepSearchWorkflow
from agent.workflows.WorkflowConfig import loadWorkflowConfig
from agent.workflows.RunStore import RunStore


# ── Echo tool ──────────────────────────────────────────────────────────────
class EchoTool(Tool):
    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="echo", description="Echo back the input text",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    def execute(self, tc: ToolCall) -> ToolResult:
        return ToolResult(tool_call_id=tc.toolCallId, tool_name="echo", result=tc.arguments.get("text", ""))


# ── Global singletons ──────────────────────────────────────────────────────
_runtime: AgentRuntime | None = None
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
_tool_registry: ToolRegistry | None = None
_command_registry: CommandRegistry | None = None
_model_name: str = ""
_model_catalog: ModelCatalog | None = None
_integration_registry: IntegrationRegistry | None = None
_workflow_registry: WorkflowRegistry | None = None
_workflow_run_store: RunStore | None = None


def buildRuntime(interactive: bool = False) -> None:
    """Initialize the Runtime with HTTPX-compatible proxy settings."""
    with compatibleProxyEnvironment():
        _buildRuntime(interactive)


def _buildRuntime(interactive: bool = False) -> None:
    """Initialize all runtime components once.

    interactive=True puts the ApprovalManager into CLI mode: write/shell tools
    and autonomous skill use prompt via input() inline (README §8.6). The
    default (False) is web/Gateway mode, where approvals block on the
    /approvals API (README §8.5).
    """
    global _runtime, _session_manager, _chat_manager, _memory_store, _skill_registry
    global _workspace_manager, _shell_manager, _attachment_store, _attachment_index, _download_registry, _preview_service
    global _approval_manager, _scheduler_manager
    global _tool_registry, _model_name, _model_catalog, _context_builder, _runtime_config, _command_registry
    global _integration_registry, _workflow_registry, _workflow_run_store

    if _runtime is not None:
        return

    _model_catalog = loadModelCatalog()
    default_context = _model_catalog.resolve()
    config = default_context.config
    _model_name = f"{default_context.selection.provider_id}:{config.model}"
    doc_config = loadDocumentConfig()
    client = CatalogLLMClient(_model_catalog)
    rc = RuntimeConfig()
    cb = ContextBuilder(rc)
    cb.setImageConfig(doc_config.image)
    _runtime_config = rc
    _context_builder = cb
    te = TokenEstimator()
    summarizer = Summarizer(client)
    cm = CompactionManager(summarizer, te, rc)

    _workspace_manager = WorkspaceManager()
    _shell_manager = ShellManager(rc.shell)
    _attachment_store = AttachmentStore()
    _attachment_index = AttachmentIndex(_attachment_store)
    _multimodal_backend = LLMMultimodalDocumentBackend(
        client, max_tokens=doc_config.vision.max_tokens,
    )
    _document_parser = DocumentParser(doc_config.parse, _multimodal_backend)
    _preview_service = DocumentPreviewService(
        _attachment_index, _document_parser, doc_config.parse,
        Path(doc_config.preview.cache_dir), doc_config.preview.max_workers,
    )
    _download_registry = DownloadRegistry()
    _approval_manager = ApprovalManager(permissions_config=loadPermissionsConfig())
    # interactive=True (CLI): approvals prompt inline via input().
    # interactive=False (web/Gateway): approvals block on the /approvals API.
    _approval_manager.interactive = interactive

    _tool_registry = ToolRegistry()
    _integration_registry = IntegrationRegistry()
    _workflow_registry = WorkflowRegistry()
    _workflow_run_store = RunStore()
    _tool_registry.register(EchoTool())
    _tool_registry.register(GetWorkspaceTool(_workspace_manager))
    _tool_registry.register(CurrentTimeTool())
    _tool_registry.register(ListDirTool(_workspace_manager))
    _tool_registry.register(ReadFileTool(_workspace_manager, _document_parser))
    _tool_registry.register(CreateFileTool(_workspace_manager))
    _tool_registry.register(OverwriteFileTool(_workspace_manager))
    _tool_registry.register(EditFileTool(_workspace_manager))
    _tool_registry.register(SearchFileTool(_workspace_manager))
    _tool_registry.register(NewShellTool(_workspace_manager, _shell_manager))
    _tool_registry.register(RunCommandTool(_workspace_manager, _shell_manager))
    _tool_registry.register(CopyAttachmentTool(_workspace_manager, _attachment_index))
    _tool_registry.register(ReadAttachmentTool(_attachment_index, _document_parser))
    _tool_registry.register(DownloadTool(_workspace_manager, _download_registry))

    _skill_registry = SkillRegistry()
    cb.setSkillRegistry(_skill_registry)
    _tool_registry.register(SelectSkillTool(_skill_registry))
    _tool_registry.register(ReadSkillResourceTool(_skill_registry))
    _tool_registry.register(RunSkillScriptTool(_skill_registry))
    _tool_registry.register(RunWorkflowTool(_workflow_registry, _workflow_run_store))

    # Shuiyuan (Discourse) integration.  The manifest keeps the client/config
    # closure local while making activation discoverable to future integrations.
    _shuiyuan_config = loadShuiyuanConfig()
    _shuiyuan_client = ShuiyuanClient(_shuiyuan_config) if _shuiyuan_config.hasApiKey else None
    def _registerShuiyuan(registry: ToolRegistry) -> str:
        assert _shuiyuan_client is not None
        for tool_cls in (
            SearchShuiyuanTool, CheckShuiyuanRepliesTool, ReadShuiyuanTopicTool,
            GetShuiyuanUserTool, LikeShuiyuanPostTool, ReactShuiyuanPostTool,
            CreateShuiyuanTopicTool, ReplyShuiyuanTool, ReadShuiyuanPostsTool,
        ):
            registry.register(tool_cls(_shuiyuan_client))
        assert _workflow_registry is not None
        _workflow_registry.register(ShuiyuanDeepSearchWorkflow(
            _shuiyuan_client, client, loadWorkflowConfig()
        ).spec())
        return "Shuiyuan tools and shuiyuan_deepsearch workflow registered"
    _integration_registry.register(IntegrationManifest(
        name="shuiyuan",
        capabilities=frozenset({"shuiyuan.read", "shuiyuan.write"}),
        enabled=lambda: _shuiyuan_client is not None,
        register_tools=_registerShuiyuan,
    ))
    # MCP (Model Context Protocol) tools - register if config/mcp.json has any
    # enabled server. Each discovered remote tool becomes a Tool via
    # MCPToolAdapter; safety defaults to shell (external commands are untrusted)
    # so calls go through the ApprovalManager unless a server overrides it.
    _mcp_servers = loadMCPConfig()
    _mcp_client = MCPClient(_mcp_servers) if _mcp_servers else None
    def _registerMcp(registry: ToolRegistry) -> str:
        assert _mcp_client is not None
        try:
            _mcp_tools = _mcp_client.discoverTools()
        except Exception as exc:
            _mcp_tools = []
            print(f"[runtime] MCP discovery failed: {exc}", file=sys.stderr)
        for _mcp_info in _mcp_tools:
            registry.register(MCPToolAdapter(_mcp_client, _mcp_info))
        return f"MCP: {len(_mcp_tools)} tool(s) from {len(_mcp_servers)} server(s)"
    _integration_registry.register(IntegrationManifest(
        name="mcp",
        capabilities=frozenset({"mcp.call"}),
        enabled=lambda: _mcp_client is not None,
        register_tools=_registerMcp,
    ))

    # Public web research is always available and never needs a provider key.
    # It is intentionally limited to search/read of public HTML content.
    _web_client = PublicWebClient()
    def _registerWeb(registry: ToolRegistry) -> str:
        registry.register(SearchWebTool(_web_client))
        registry.register(ReadWebPageTool(_web_client))
        return "Public web search and page-reading tools registered"
    _integration_registry.register(IntegrationManifest(
        name="web",
        capabilities=frozenset({"web.read"}),
        enabled=lambda: True,
        register_tools=_registerWeb,
    ))

    # Canvas LMS tools - register if config/canvas.json has a token. Read-only
    # tools list/fetch academic data and may be exposed in Chat; write tools
    # either land files in the session workspace or submit to Canvas, so they
    # remain Session-only through AgentRuntime's Chat allow-list.
    _canvas_config = loadCanvasConfig()
    _canvas_client = CanvasClient(_canvas_config.base_url, _canvas_config.token) if _canvas_config.hasToken else None
    def _registerCanvas(registry: ToolRegistry) -> str:
        assert _canvas_client is not None
        for _CT in (ListCoursesTool, ListAssignmentsTool, GetAssignmentDetailTool,
                    ListAnnouncementsTool, ListQuizzesTool, GetTodoTool, ListFilesTool,
                    GetCourseUpdatesTool):
            registry.register(_CT(_canvas_client))
        registry.register(ExtractAssignmentLinksTool(_canvas_client, client))
        registry.register(DownloadFileTool(_canvas_client, _workspace_manager))
        registry.register(UploadSubmissionFileTool(_canvas_client, _workspace_manager))
        registry.register(SubmitAssignmentTool(_canvas_client))
        return f"Canvas tools registered (upload_strategy={CanvasClient.UPLOAD_STRATEGY})"
    _integration_registry.register(IntegrationManifest(
        name="canvas",
        capabilities=frozenset({"canvas.read", "canvas.write"}),
        enabled=lambda: _canvas_client is not None,
        register_tools=_registerCanvas,
    ))

    activation = _integration_registry.activateAll(_tool_registry)
    if _shuiyuan_client is None:
        print("[runtime] Shuiyuan API key not configured; run 'python -m app.shuiyuan' to set up.")
    if _canvas_client is None:
        print(
            "[runtime] Canvas token not configured; set 'token' in config/canvas.json",
            file=sys.stderr,
        )
    for _name, _message in activation.items():
        if _message:
            print(f"[runtime] {_message}", file=sys.stderr)

    executor = ToolExecutor(_tool_registry)
    _session_manager = SessionManager(
        model_selection_factory=lambda: _model_catalog.defaultSelection
    )
    _chat_manager = ChatManager(
        model_selection_factory=lambda: _model_catalog.defaultSelection
    )
    _memory_store = MemoryStore()

    _runtime = AgentRuntime(
        session_manager=_session_manager, llm_client=client,
        context_builder=cb, compaction_manager=cm,
        tool_registry=_tool_registry, tool_executor=executor,
        runtime_config=rc, approval_manager=_approval_manager,
        workspace_manager=_workspace_manager,
        chat_manager=_chat_manager,
        model_catalog=_model_catalog,
    )
    _runtime.setSkillRegistry(_skill_registry)

    _scheduler_manager = SchedulerManager(_runtime, _session_manager, chat_manager=_chat_manager)
    _scheduler_manager.start()
    # Cascade session-scoped data on session delete (attachments, shells,
    # approvals, skill-usage, scheduler tasks) - README §2.5 lifecycle.
    _session_manager.registerSessionCleaner(_attachment_index)
    _session_manager.registerSessionCleaner(_shell_manager)
    _session_manager.registerSessionCleaner(_approval_manager)
    _session_manager.registerSessionCleaner(_runtime.usageTracker())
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
        agent_runtime=_runtime,
    ))
    _command_registry.registerAll(buildSkillCommands(_skill_registry, _runtime.usageTracker()))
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


def getRuntime() -> AgentRuntime:
    assert _runtime is not None
    return _runtime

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
    if _runtime is None or _model_catalog is None:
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

def getToolRegistry() -> ToolRegistry:
    assert _tool_registry is not None
    return _tool_registry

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


def buildGatewayApp(session_manager: SessionManager, agent_runtime: AgentRuntime):
    """Build the Gateway FastAPI app wired with all Runtime singletons.

    Single source of dependency-wiring for both entry points (webserver,
    desktop). Fails loudly if the runtime isn't built - never constructs
    fallback instances that would split state ownership from the bridge
    singletons.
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
        workspace_manager=getWorkspaceManager(),
        download_registry=getDownloadRegistry(),
        approval_manager=getApprovalManager(),
        command_registry=getCommandRegistry(),
        intent_executor=IntentExecutor(session_manager, getChatManager(), approval_manager=getApprovalManager()),
        scheduler_manager=getSchedulerManager(),
        preview_service=getPreviewService(),
        skill_registry=getSkillRegistry(),
        chat_manager=getChatManager(),
        workflow_registry=getWorkflowRegistry(),
        workflow_run_store=getWorkflowRunStore(),
    )
