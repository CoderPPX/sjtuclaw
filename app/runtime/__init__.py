"""Runtime bridge - singleton runtime accessible from all entry points.

Owns the process-wide singletons (AgentRuntime, managers, stores) and the
tool registry. Entry points (webserver, future UIs) call buildRuntime() once
then use the getters.
"""

from __future__ import annotations

from agent.documents.DocumentConfig import loadDocumentConfig
from agent.documents.DocumentParser import DocumentParser
from agent.documents.DocumentPreviewService import DocumentPreviewService
from agent.documents.MultimodalDocumentBackend import LLMMultimodalDocumentBackend
from pathlib import Path
from agent.providers.ModelLoader import loadModel
from agent.providers.LLMClient import LLMClient
from agent.sessions.SessionManager import SessionManager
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
from agent.shuiyuan.ShuiyuanConfig import loadShuiyuanConfig
from agent.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.shuiyuan.ShuiyuanTools import (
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
from agent.skills.SkillRegistry import SkillRegistry
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.approval.ApprovalManager import ApprovalManager
from agent.approval.PermissionsConfig import loadPermissionsConfig
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore
from gateway.DownloadRegistry import DownloadRegistry
from gateway.LocalFileReader import LocalFileReader
from app.runtime.commands import CommandRegistry, PathCompleter, buildSessionCommands
from app.runtime.commands.MemoryCommands import buildMemoryCommands
from app.runtime.commands.CompactCommands import buildCompactCommands
from app.runtime.commands.SkillCommands import buildSkillCommands
from app.runtime.commands.ExitCommands import buildExitCommand
from app.runtime.commands.FileCommands import buildFileCommands
from app.runtime.commands.ApprovalCommands import buildApprovalCommands
from agent.runtime.AgentRuntime import AgentRuntime
from agent.scheduler.SchedulerManager import SchedulerManager


# ── Echo tool ──────────────────────────────────────────────────────────────
class EchoTool(Tool):
    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="echo", description="Echo back the input text",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    def execute(self, tc: ToolCall) -> ToolResult:
        return ToolResult(tool_call_id=tc.tool_call_id, tool_name="echo", result=tc.arguments.get("text", ""))


# ── Global singletons ──────────────────────────────────────────────────────
_runtime: AgentRuntime | None = None
_session_manager: SessionManager | None = None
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


def buildRuntime(interactive: bool = False) -> None:
    """Initialize all runtime components once.

    interactive=True puts the ApprovalManager into CLI mode: write/shell tools
    and autonomous skill use prompt via input() inline (README §8.6). The
    default (False) is web/Gateway mode, where approvals block on the
    /approvals API (README §8.5).
    """
    global _runtime, _session_manager, _memory_store, _skill_registry
    global _workspace_manager, _shell_manager, _attachment_store, _attachment_index, _download_registry, _preview_service
    global _approval_manager, _scheduler_manager
    global _tool_registry, _model_name, _context_builder, _runtime_config, _command_registry

    if _runtime is not None:
        return

    config = loadModel()
    _model_name = f"{config.type}:{config.model}"
    doc_config = loadDocumentConfig()
    client = LLMClient(config)
    rc = RuntimeConfig()
    cb = ContextBuilder(rc)
    cb.setImageConfig(doc_config.image)
    _runtime_config = rc
    _context_builder = cb
    te = TokenEstimator()
    summarizer = Summarizer(client)
    cm = CompactionManager(summarizer, te, rc)

    _workspace_manager = WorkspaceManager()
    _shell_manager = ShellManager()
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
    _tool_registry.register(EchoTool())
    _tool_registry.register(GetWorkspaceTool(_workspace_manager))
    _tool_registry.register(CurrentTimeTool())
    _tool_registry.register(ListDirTool(_workspace_manager))
    _tool_registry.register(ReadFileTool(_workspace_manager))
    _tool_registry.register(CreateFileTool(_workspace_manager))
    _tool_registry.register(OverwriteFileTool(_workspace_manager))
    _tool_registry.register(EditFileTool(_workspace_manager))
    _tool_registry.register(SearchFileTool(_workspace_manager))
    _tool_registry.register(NewShellTool(_workspace_manager, _shell_manager))
    _tool_registry.register(RunCommandTool(_workspace_manager, _shell_manager))
    _tool_registry.register(CopyAttachmentTool(_workspace_manager, _attachment_index))
    _tool_registry.register(ReadAttachmentTool(_attachment_index))
    _tool_registry.register(DownloadTool(_workspace_manager, _download_registry))

    _skill_registry = SkillRegistry()
    cb.setSkillRegistry(_skill_registry)
    _tool_registry.register(SelectSkillTool(_skill_registry))
    _tool_registry.register(ReadSkillResourceTool(_skill_registry))
    _tool_registry.register(RunSkillScriptTool(_skill_registry))

    # Shuiyuan (Discourse) tools - register if API key configured.
    _shuiyuan_config = loadShuiyuanConfig()
    if _shuiyuan_config.hasApiKey:
        _shuiyuan_client = ShuiyuanClient(_shuiyuan_config)
        _tool_registry.register(SearchShuiyuanTool(_shuiyuan_client))
        _tool_registry.register(CheckShuiyuanRepliesTool(_shuiyuan_client))
        _tool_registry.register(ReadShuiyuanTopicTool(_shuiyuan_client))
        _tool_registry.register(GetShuiyuanUserTool(_shuiyuan_client))
        _tool_registry.register(LikeShuiyuanPostTool(_shuiyuan_client))
        _tool_registry.register(ReactShuiyuanPostTool(_shuiyuan_client))
        _tool_registry.register(CreateShuiyuanTopicTool(_shuiyuan_client))
        _tool_registry.register(ReplyShuiyuanTool(_shuiyuan_client))
        _tool_registry.register(ReadShuiyuanPostsTool(_shuiyuan_client))
    else:
        print("[runtime] Shuiyuan API key not configured; run 'python -m app.shuiyuan' to set up.")

    executor = ToolExecutor(_tool_registry)
    _session_manager = SessionManager()
    _memory_store = MemoryStore()

    _runtime = AgentRuntime(
        session_manager=_session_manager, llm_client=client,
        context_builder=cb, compaction_manager=cm,
        tool_registry=_tool_registry, tool_executor=executor,
        runtime_config=rc, approval_manager=_approval_manager,
        workspace_manager=_workspace_manager,
    )
    _runtime.setSkillRegistry(_skill_registry)

    _scheduler_manager = SchedulerManager(_runtime, _session_manager)
    _scheduler_manager.start()
    # Cascade session-scoped data on session delete (attachments, shells,
    # approvals, skill-usage, scheduler tasks) - README §2.5 lifecycle.
    _session_manager.registerSessionCleaner(_attachment_index)
    _session_manager.registerSessionCleaner(_shell_manager)
    _session_manager.registerSessionCleaner(_approval_manager)
    _session_manager.registerSessionCleaner(_runtime.usageTracker())
    _session_manager.registerSessionCleaner(_scheduler_manager)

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
    _command_registry.registerAll(buildCompactCommands(_session_manager, cm))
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

def reloadModels() -> str:
    """Re-read config/models.json and rebuild the active LLM client.

    Called by the config router after the user changes the default model.
    Returns the new model display name (or empty string on failure).
    """
    global _model_name
    if _runtime is None:
        return ""
    try:
        config = loadModel()
        _model_name = f"{config.type}:{config.model}"
        _runtime.setLlmClient(LLMClient(config))
        return _model_name
    except Exception:
        return _model_name

def getToolRegistry() -> ToolRegistry:
    assert _tool_registry is not None
    return _tool_registry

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
        workspace_manager=getWorkspaceManager(),
        download_registry=getDownloadRegistry(),
        approval_manager=getApprovalManager(),
        command_registry=getCommandRegistry(),
        intent_executor=IntentExecutor(session_manager, approval_manager=getApprovalManager()),
        scheduler_manager=getSchedulerManager(),
        preview_service=getPreviewService(),
        skill_registry=getSkillRegistry(),
    )
