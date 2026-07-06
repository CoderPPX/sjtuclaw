"""Input widget with slash command support."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Input, Static, ListView, ListItem, Label
from textual.screen import ModalScreen
from textual import work

from app.cli.command_registry import loadRuntimeCommands, CompletionEngine, CommandDefinition
from app.cli.runtime import getSessionManager, getMemoryStore, getSkillRegistry


class CommandPalette(ModalScreen):
    """Slash command completion popup."""

    def __init__(self, prefix: str, engine: CompletionEngine) -> None:
        super().__init__()
        self._prefix = prefix
        self._engine = engine
        self._matches: list[CommandDefinition] = []

    def compose(self) -> ComposeResult:
        yield ListView(id="cmd-list", classes="cmd-palette")

    def on_mount(self) -> None:
        self._update()

    def _update(self) -> None:
        prefix = self._prefix
        self._matches = self._engine.fuzzyMatch(prefix)
        lv = self.query_one("#cmd-list", ListView)
        lv.clear()
        for cmd in self._matches:
            lv.append(ListItem(Label(f"/{cmd.name}  —  {cmd.description}")))

    def setPrefix(self, prefix: str) -> None:
        self._prefix = prefix
        self._update()

    def selectCurrent(self) -> str | None:
        lv = self.query_one("#cmd-list", ListView)
        item = lv.highlighted_child
        if item is not None:
            idx = lv.index
        else:
            idx = 0
        if idx is not None and idx < len(self._matches):
            return f"/{self._matches[idx].name}"
        return None


class CliInput(Static):
    """Bottom input bar with command palette support."""

    def __init__(self) -> None:
        super().__init__()
        self._commands = loadRuntimeCommands()
        self._engine = CompletionEngine(self._commands)
        self._cmd_palette: CommandPalette | None = None
        self._history: list[str] = []
        self._history_idx = -1

    def compose(self) -> ComposeResult:
        yield Input(placeholder="> Type a message or / for commands...", id="msg-input")

    def on_input_changed(self, event: Input.Changed) -> None:
        value = event.value
        if value.startswith("/"):
            self._showPalette(value)
        else:
            self._hidePalette()

    def _showPalette(self, prefix: str) -> None:
        if self._cmd_palette is None:
            self._cmd_palette = CommandPalette(prefix[1:], self._engine)
            self.app.push_screen(self._cmd_palette)
        else:
            self._cmd_palette.setPrefix(prefix[1:])

    def _hidePalette(self) -> None:
        if self._cmd_palette:
            self.app.pop_screen()
            self._cmd_palette = None

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        self._history.append(text)
        self._history_idx = len(self._history)

        inp = self.query_one("#msg-input", Input)
        inp.clear()
        inp.disabled = True

        if text.startswith("/"):
            self._handleCommand(text)
        else:
            self._sendMessage(text)

    def _sendMessage(self, text: str) -> None:
        from app.cli.widgets.conversation import ConversationView
        cv = self.app.screen.query(ConversationView).first()
        if cv:
            cv.sendMessage(text)
        inp = self.query_one("#msg-input", Input)
        inp.disabled = False
        inp.focus()

    def _handleCommand(self, text: str) -> None:
        parts = text.split()
        cmd = parts[0][1:] if parts else ""
        inp = self.query_one("#msg-input", Input)
        sm = getSessionManager()

        try:
            if cmd == "help":
                for c in self._commands:
                    desc = c.description or "No description"
                    print(f"  /{c.name:<20} {desc}")
            elif cmd == "session":
                self._handleSession(parts[1:], sm)
            elif cmd == "memory":
                self._handleMemory(parts[1:])
            elif cmd == "exit":
                sm.saveAll()
                self.app.exit()
            elif cmd == "clear":
                cur = sm.current()
                if cur:
                    cur.conversation.clear()
            elif cmd in ("skill", "skills"):
                if len(parts) >= 2 and parts[1] == "list":
                    reg = getSkillRegistry()
                    for s in reg.listAll():
                        print(f"  {s.name}: {s.description}")
                elif len(parts) >= 3:
                    # /skill <name> <task>
                    skill_name = parts[1]
                    task = " ".join(parts[2:])
                    from app.cli.runtime import getChatService
                    try:
                        reply = getChatService().sendWithSkill(task, skill_name)
                        print(f"Assistant> {reply}")
                    except Exception as e:
                        print(f"Error: {e}")
                else:
                    print("Usage: /skill <name> <task>")
            elif cmd == "tools":
                from app.cli.runtime import getRuntime
                for td in getRuntime()._tool_registry.definitions():
                    print(f"  {td.name}: {td.description}")
            elif cmd == "schedule":
                if len(parts) >= 2 and parts[1] == "list":
                    from app.cli.runtime import getSchedulerManager
                    for t in getSchedulerManager().listTasks():
                        status = "enabled" if t.enabled else "disabled"
                        print(f"  {t.task_id[:8]} [{status}] {t.name}")
                else:
                    print("Usage: /schedule list")
            elif cmd == "approval":
                from app.cli.runtime import getApprovalManager
                if len(parts) >= 2 and parts[1] == "list":
                    for a in getApprovalManager().listPending():
                        print(f"  {a.approval_id[:8]} {a.tool_name} [{a.status}]")
                elif len(parts) >= 3 and parts[1] == "approve":
                    getApprovalManager().approve(parts[2])
                elif len(parts) >= 3 and parts[1] == "reject":
                    getApprovalManager().reject(parts[2])
            else:
                self.notify(f"Unknown command: {text}. Type /help for commands.", severity="warning")
        except Exception as e:
            self.notify(f"Command failed: {e}", severity="error")
        finally:
            inp.disabled = False

    def _handleSession(self, parts: list[str], sm) -> None:
        if not parts:
            return
        sub = parts[0]
        if sub == "new":
            title = " ".join(parts[1:]) if len(parts) > 1 else "Default"
            s = sm.new()
            s.title = title
            try:
                from app.cli.runtime import getSchedulerManager
            except Exception:
                pass
        elif sub == "list":
            for s in sm.list():
                cur = sm.current()
                marker = " ◀" if s.session_id == cur.session_id else ""
                print(f"  {s.session_id[:8]} {s.title}{marker}")
        elif sub == "switch" and len(parts) >= 2:
            sm.switch(parts[1])
        elif sub == "delete" and len(parts) >= 2:
            sm.delete(parts[1])

    def _handleMemory(self, parts: list[str]) -> None:
        ms = getMemoryStore()
        if not parts:
            return
        sub = parts[0]
        if sub == "list":
            for m in ms.list():
                print(f"  {m.memory_id[:8]} {m.content}")
        elif sub == "add" and len(parts) >= 2:
            ms.add(" ".join(parts[1:]))
        elif sub == "delete" and len(parts) >= 2:
            ms.delete(parts[1])
