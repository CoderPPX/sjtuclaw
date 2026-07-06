import sys

from agent.providers.model_loader import loadModel, ModelLoadError
from agent.providers.llm_client import LLMClient, LLMError
from agent.sessions.session_manager import SessionManager
from agent.context.context_builder import ContextBuilder, ContextBuildError
from agent.context.runtime_config import RuntimeConfig, RuntimeConfigError
from agent.context.token_estimator import TokenEstimator
from agent.context.summarizer import Summarizer
from agent.context.compaction_manager import CompactionManager
from agent.memory.memory_store import MemoryStore
from agent.tools.tool_registry import ToolRegistry
from agent.tools.tool_executor import ToolExecutor
from agent.tools.tool import Tool
from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool_call import ToolCall
from agent.tools.tool_result import ToolResult
from agent.tools.workspace_tools import (
    SetWorkspaceTool, GetWorkspaceTool, UpdateFileTool, ShellTool, DownloadTool,
)
from agent.tools.skill_tools import SelectSkillTool
from agent.skills.skill_registry import SkillRegistry
from agent.skills.skill_usage import SkillUsageTracker
from agent.workspace.workspace_manager import WorkspaceManager
from agent.approval.approval_manager import ApprovalManager
from agent.runtime.agent_runtime import AgentRuntime
from agent.runtime.chat_service import ChatService
from agent.scheduler.scheduler_manager import SchedulerManager


class EchoTool(Tool):
    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="echo", description="Echo back the input text",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    def execute(self, tc: ToolCall) -> ToolResult:
        return ToolResult(tool_call_id=tc.tool_call_id, tool_name="echo", result=tc.arguments.get("text", ""))


def handleSessionCommand(args: str, sm: SessionManager) -> bool:
    parts = args.strip().split()
    if not parts: return False
    cmd = parts[0]
    if cmd == "new": print(f"Created: {sm.new().session_id[:8]}")
    elif cmd == "list":
        for s in sm.list():
            marker = " ←" if s.session_id == sm.current().session_id else ""
            print(f"  {s.session_id[:8]} {s.title}{marker}")
    elif cmd == "switch" and len(parts) >= 2:
        s = sm.switch(parts[1]); print(f"Switched: {s.session_id[:8]}" if s else "Not found")
    elif cmd == "rename" and len(parts) >= 3:
        print("Renamed" if sm.rename(parts[1], " ".join(parts[2:])) else "Not found")
    elif cmd == "delete" and len(parts) >= 2:
        print(f"Deleted" if sm.delete(parts[1]) else "Not found")
    else: return False
    return True


def handleMemoryCommand(args: str, ms: MemoryStore) -> bool:
    parts = args.strip().split()
    if not parts: return False
    cmd = parts[0]
    if cmd == "add" and len(parts) >= 2:
        print(f"Added: {ms.add(' '.join(parts[1:])).memory_id[:8]}")
    elif cmd == "list":
        memories = ms.list()
        if not memories: print("No memories.")
        else:
            for m in memories: print(f"  {m.memory_id[:8]} {m.content}")
    elif cmd == "delete" and len(parts) >= 2:
        ms.delete(parts[1]); print(f"Deleted: {parts[1][:8]}")
    else: return False
    return True


def handleScheduleCommand(args: str, sm: SchedulerManager) -> bool:
    parts = args.strip().split()
    if not parts: return False
    cmd = parts[0]
    if cmd == "create" and len(parts) >= 4:
        session = sm._session_manager.current()
        if session is None:
            print("No active session.", file=sys.stderr)
            return True
        t = sm.createTask(session.session_id, parts[1], " ".join(parts[3:]), parts[2].replace("_", " "))
        print(f"Task: {t.task_id[:8]}")
    elif cmd == "delete" and len(parts) >= 2: print("Deleted" if sm.deleteTask(parts[1]) else "Not found")
    elif cmd == "enable" and len(parts) >= 2: print("Enabled" if sm.enableTask(parts[1]) else "Not found")
    elif cmd == "disable" and len(parts) >= 2: print("Disabled" if sm.disableTask(parts[1]) else "Not found")
    elif cmd == "list":
        tasks = sm.listTasks()
        if not tasks: print("No tasks.")
        else:
            for t in tasks: print(f"  {t.task_id[:8]} [{t.cron_expression}] {t.name}")
    elif cmd == "trigger" and len(parts) >= 2: print("Triggered" if sm.triggerTask(parts[1]) else "Not found")
    else: return False
    return True


def handleApprovalCommand(args: str, am: ApprovalManager) -> bool:
    parts = args.strip().split()
    if not parts: return False
    cmd = parts[0]
    if cmd == "list":
        pending = am.listPending()
        if not pending: print("No pending approvals.")
        else:
            for a in pending: print(f"  {a.approval_id[:8]} {a.tool_name} [{a.status}]")
    elif cmd == "approve" and len(parts) >= 2:
        print(f"Approved" if am.approve(parts[1]) else "Not found")
    elif cmd == "reject" and len(parts) >= 2:
        print(f"Rejected" if am.reject(parts[1]) else "Not found")
    else: return False
    return True


def handleSkillCommand(args: str, registry: SkillRegistry, chat_service: ChatService) -> bool:
    parts = args.strip().split()
    if not parts: return False
    cmd = parts[0]

    if cmd == "list":
        skills = registry.listAll()
        if not skills: print("No skills available.")
        else:
            for s in skills: print(f"  {s.name}: {s.description}")
        return True

    elif cmd == "show" and len(parts) >= 2:
        skill = registry.get(parts[1])
        if skill is None:
            print(f"Skill not found: {parts[1]}")
        else:
            print(skill.toContextBlock())
        return True

    elif cmd == "usage":
        tracker = SkillUsageTracker()
        session = chat_service._session_manager.current()
        if session:
            records = tracker.listForSession(session.session_id)
            if not records: print("No skill usage for this session.")
            else:
                for r in records:
                    print(f"  {r['skill_name']} ({r['source']}) at {r['created_at']}")
        return True

    # Explicit skill: /skill <name> <task>
    elif len(parts) >= 2:
        skill_name = parts[0]
        task = " ".join(parts[1:])
        skill = registry.get(skill_name)
        if skill is None:
            print(f"Skill not found: {skill_name}")
        else:
            try:
                reply = chat_service.sendWithSkill(task, skill_name)
                print(f"Assistant> {reply}")
            except LLMError as e:
                print(f"LLM request failed: {e}", file=sys.stderr)
            except Exception as e:
                print(f"Unexpected error: {e}", file=sys.stderr)
        return True

    return False


def main() -> None:
    try: config = loadModel()
    except ModelLoadError as e: print(f"Error: {e}", file=sys.stderr); sys.exit(1)
    try: client = LLMClient(config)
    except LLMError as e: print(f"Error: {e}", file=sys.stderr); sys.exit(1)
    try: rc = RuntimeConfig()
    except RuntimeConfigError as e: print(f"Error: {e}", file=sys.stderr); sys.exit(1)
    try: cb = ContextBuilder(rc)
    except ContextBuildError as e: print(f"Error: {e}", file=sys.stderr); sys.exit(1)

    te = TokenEstimator()
    wm = WorkspaceManager()
    am = ApprovalManager()
    am.interactive = True

    # Skill registry
    skill_registry = SkillRegistry()
    cb.setSkillRegistry(skill_registry)

    # Tools
    tr = ToolRegistry()
    tr.register(EchoTool())
    tr.register(SetWorkspaceTool(wm))
    tr.register(GetWorkspaceTool(wm))
    tr.register(UpdateFileTool(wm))
    tr.register(ShellTool(wm))
    tr.register(DownloadTool(wm))
    tr.register(SelectSkillTool(skill_registry))

    executor = ToolExecutor(tr)
    summarizer = Summarizer(client)
    cm = CompactionManager(summarizer, te, rc)
    sm = SessionManager()
    ms = MemoryStore()

    ar = AgentRuntime(sm, client, cb, cm, tr, executor, rc, am, wm)
    ar.setSkillRegistry(skill_registry)

    sched_mgr = SchedulerManager(ar, sm)
    sched_mgr.start()
    cs = ChatService(sm, ar)

    while True:
        try: user_input = input("User> ")
        except (EOFError, KeyboardInterrupt): print(); break
        text = user_input.strip()
        if text == "/exit": sched_mgr.stop(); sm.saveAll(); print("bye."); break
        if not text: continue
        if text.startswith("/session"): handleSessionCommand(text[len("/session"):], sm); continue
        if text.startswith("/memory"): handleMemoryCommand(text[len("/memory"):], ms); continue
        if text.startswith("/schedule"): handleScheduleCommand(text[len("/schedule"):], sched_mgr); continue
        if text.startswith("/approval"): handleApprovalCommand(text[len("/approval"):], am); continue
        if text.startswith("/skill"): handleSkillCommand(text[len("/skill"):], skill_registry, cs); continue
        if text == "/tools":
            for t in tr.listAll(): print(f"  {t.definition.name}: {t.definition.description}")
            continue
        try:
            reply = cs.send(text)
            print(f"Assistant> {reply}")
        except LLMError as e:
            print(f"LLM request failed: {e}", file=sys.stderr)
        except Exception as e:
            print(f"Unexpected error: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
