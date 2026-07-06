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
from agent.runtime.agent_runtime import AgentRuntime
from agent.runtime.chat_service import ChatService
from agent.scheduler.scheduler_manager import SchedulerManager
from agent.scheduler.task import SchedulerTask


class EchoTool(Tool):
    """Simple echo tool for testing."""

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="echo",
            description="Echo back the input text",
            parameters={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "The text to echo",
                    },
                },
                "required": ["text"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        text = tool_call.arguments.get("text", "")
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="echo",
            result=text,
        )


def handleSessionCommand(args: str, session_manager: SessionManager) -> bool:
    parts = args.strip().split()
    if not parts:
        return False
    cmd = parts[0]

    if cmd == "new":
        s = session_manager.new()
        print(f"Created session: {s.session_id[:8]} ({s.title})")
        return True
    elif cmd == "list":
        for s in session_manager.list():
            marker = " ← current" if s.session_id == session_manager.current().session_id else ""
            print(f"  {s.session_id[:8]} {s.title}{marker}")
        return True
    elif cmd == "switch" and len(parts) >= 2:
        s = session_manager.switch(parts[1])
        if s:
            print(f"Switched to session: {s.session_id[:8]} ({s.title})")
        else:
            print(f"Session not found: {parts[1]}")
        return True
    elif cmd == "rename" and len(parts) >= 3:
        if session_manager.rename(parts[1], " ".join(parts[2:])):
            print("Session renamed.")
        else:
            print(f"Session not found: {parts[1]}")
        return True
    elif cmd == "delete" and len(parts) >= 2:
        if session_manager.delete(parts[1]):
            print(f"Session deleted. Current: {session_manager.current().session_id[:8]}")
        else:
            print(f"Session not found: {parts[1]}")
        return True
    return False


def handleMemoryCommand(args: str, memory_store: MemoryStore) -> bool:
    parts = args.strip().split()
    if not parts:
        return False
    cmd = parts[0]

    if cmd == "add" and len(parts) >= 2:
        mem = memory_store.add(" ".join(parts[1:]))
        print(f"Memory added: {mem.memory_id[:8]}")
        return True
    elif cmd == "list":
        memories = memory_store.list()
        if not memories:
            print("No memories.")
        else:
            for m in memories:
                print(f"  {m.memory_id[:8]} {m.content}")
        return True
    elif cmd == "delete" and len(parts) >= 2:
        memory_store.delete(parts[1])
        print(f"Memory deleted: {parts[1][:8]}")
        return True
    return False


def handleScheduleCommand(args: str, scheduler_manager: SchedulerManager) -> bool:
    """Handle /schedule commands. Returns True if handled."""
    parts = args.strip().split()
    if not parts:
        return False
    cmd = parts[0]
    session = scheduler_manager._session_manager.current()

    if cmd == "create" and len(parts) >= 4:
        # /schedule create <name> <cron> <prompt...>
        # cron format: */5 * * * * → use underscore: */5_*_*_*_*
        name = parts[1]
        cron = parts[2].replace("_", " ")
        prompt = " ".join(parts[3:])
        if not session:
            print("No active session.")
            return True
        task = scheduler_manager.createTask(session.session_id, name, prompt, cron)
        print(f"Task created: {task.task_id[:8]} ({name})")
        return True

    elif cmd == "update" and len(parts) >= 4:
        task_id = parts[1]
        field = parts[2]
        value = " ".join(parts[3:])
        kwargs = {}
        if field == "name":
            kwargs["name"] = value
        elif field == "prompt":
            kwargs["prompt"] = value
        elif field == "cron":
            kwargs["cron_expression"] = value.replace("_", " ")
        if scheduler_manager.updateTask(task_id, **kwargs):
            print("Task updated.")
        else:
            print("Task not found.")
        return True

    elif cmd == "delete" and len(parts) >= 2:
        if scheduler_manager.deleteTask(parts[1]):
            print("Task deleted.")
        else:
            print("Task not found.")
        return True

    elif cmd == "enable" and len(parts) >= 2:
        if scheduler_manager.enableTask(parts[1]):
            print("Task enabled.")
        else:
            print("Task not found.")
        return True

    elif cmd == "disable" and len(parts) >= 2:
        if scheduler_manager.disableTask(parts[1]):
            print("Task disabled.")
        else:
            print("Task not found.")
        return True

    elif cmd == "list":
        tasks = scheduler_manager.listTasks()
        if not tasks:
            print("No scheduled tasks.")
        else:
            for t in tasks:
                status = "enabled" if t.enabled else "disabled"
                print(f"  {t.task_id[:8]} [{status}] {t.name} ({t.cron_expression})")
        return True

    elif cmd == "trigger" and len(parts) >= 2:
        if scheduler_manager.triggerTask(parts[1]):
            print("Task triggered.")
        else:
            print("Task not found.")
        return True

    return False


def handleToolsCommand(tool_registry: ToolRegistry) -> None:
    tools = tool_registry.listAll()
    if not tools:
        print("No tools registered.")
    else:
        for t in tools:
            print(f"  {t.definition.name}: {t.definition.description}")


def main() -> None:
    try:
        config = loadModel()
    except ModelLoadError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        client = LLMClient(config)
    except LLMError as e:
        print(f"Failed to initialize LLM client: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        runtime_config = RuntimeConfig()
    except RuntimeConfigError as e:
        print(f"Runtime configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        context_builder = ContextBuilder(runtime_config)
    except ContextBuildError as e:
        print(f"Context configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    token_estimator = TokenEstimator()
    summarizer = Summarizer(client)
    compaction_manager = CompactionManager(summarizer, token_estimator, runtime_config)

    tool_registry = ToolRegistry()
    tool_registry.register(EchoTool())
    tool_executor = ToolExecutor(tool_registry)

    session_manager = SessionManager()
    memory_store = MemoryStore()

    agent_runtime = AgentRuntime(
        session_manager=session_manager,
        llm_client=client,
        context_builder=context_builder,
        compaction_manager=compaction_manager,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
        runtime_config=runtime_config,
    )

    scheduler_manager = SchedulerManager(agent_runtime, session_manager)
    scheduler_manager.start()

    chat_service = ChatService(session_manager, agent_runtime)

    while True:
        try:
            user_input = input("User> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        text = user_input.strip()

        if text == "/exit":
            scheduler_manager.stop()
            session_manager.saveAll()
            print("bye.")
            break

        if not text:
            continue

        if text.startswith("/session"):
            handleSessionCommand(text[len("/session"):], session_manager)
            continue

        if text.startswith("/memory"):
            handleMemoryCommand(text[len("/memory"):], memory_store)
            continue

        if text.startswith("/schedule"):
            handleScheduleCommand(text[len("/schedule"):], scheduler_manager)
            continue

        if text == "/tools":
            handleToolsCommand(tool_registry)
            continue

        try:
            reply = chat_service.send(text)
            print(f"Assistant> {reply}")
        except LLMError as e:
            print(f"LLM request failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
