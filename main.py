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
from agent.runtime.chat_service import ChatService


def handleSessionCommand(args: str, session_manager: SessionManager) -> bool:
    """Handle /session commands. Returns True if handled."""
    parts = args.strip().split()
    if not parts:
        return False

    cmd = parts[0]

    if cmd == "new":
        session = session_manager.new()
        print(f"Created session: {session.session_id[:8]} ({session.title})")
        return True

    elif cmd == "list":
        for s in session_manager.list():
            marker = " ← current" if s.session_id == session_manager.current().session_id else ""
            print(f"  {s.session_id[:8]} {s.title}{marker}")
        return True

    elif cmd == "switch" and len(parts) >= 2:
        session = session_manager.switch(parts[1])
        if session:
            print(f"Switched to session: {session.session_id[:8]} ({session.title})")
        else:
            print(f"Session not found: {parts[1]}")
        return True

    elif cmd == "rename" and len(parts) >= 3:
        if session_manager.rename(parts[1], " ".join(parts[2:])):
            print(f"Session renamed.")
        else:
            print(f"Session not found: {parts[1]}")
        return True

    elif cmd == "delete" and len(parts) >= 2:
        if session_manager.delete(parts[1]):
            current = session_manager.current()
            print(f"Session deleted. Current: {current.session_id[:8]} ({current.title})")
        else:
            print(f"Session not found: {parts[1]}")
        return True

    return False


def handleMemoryCommand(args: str, memory_store: MemoryStore) -> bool:
    """Handle /memory commands. Returns True if handled."""
    parts = args.strip().split()
    if not parts:
        return False

    cmd = parts[0]

    if cmd == "add" and len(parts) >= 2:
        content = " ".join(parts[1:])
        mem = memory_store.add(content)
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

    session_manager = SessionManager()
    memory_store = MemoryStore()
    chat_service = ChatService(session_manager, client, context_builder, compaction_manager)

    while True:
        try:
            user_input = input("User> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        text = user_input.strip()

        if text == "/exit":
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

        try:
            reply = chat_service.send(text)
            print(f"Assistant> {reply}")
        except LLMError as e:
            print(f"LLM request failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
