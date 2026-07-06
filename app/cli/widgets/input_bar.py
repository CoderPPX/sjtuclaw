"""Input bar with non-modal slash command palette."""

from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Input, Static
from textual import events

from app.cli.command_registry import CommandDefinition, CompletionEngine, loadRuntimeCommands
from app.cli.runtime import (
    getSessionManager, getSkillRegistry, getSchedulerManager, getMemoryStore,
)


class CommandPalette(Vertical):
    """Floating, non-modal command completion panel. Does NOT steal focus."""

    DEFAULT_CSS = """
    CommandPalette {
        layer: overlay;
        dock: bottom;
        offset: 0 -3;
        width: 1fr;
        max-height: 14;
        border: solid $accent;
        background: $surface;
        display: none;
    }
    CommandPalette.visible { display: block; }
    #cmd-list { height: 1fr; }
    .cmd-item { padding: 0 1; }
    .cmd-item--sel { background: $primary; color: $text; text-style: bold; }
    .cmd-item--dim { color: $text-muted; }
    #cmd-help { height: 2; padding: 0 1; color: $text-muted; border-top: solid $border; background: $boost; }
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._engine = CompletionEngine(loadRuntimeCommands())
        self._matches: list[CommandDefinition] = []
        self._selected: int = 0

    def compose(self) -> ComposeResult:
        yield Static(id="cmd-list")
        yield Static(id="cmd-help")

    def show(self, prefix: str) -> None:
        self._compute(prefix)
        self.add_class("visible")

    def hide(self) -> None:
        self.remove_class("visible")
        self._matches = []
        self._selected = 0

    @property
    def visible(self) -> bool:
        return self.has_class("visible")

    def _compute(self, prefix: str) -> None:
        # Strip leading "/"
        body = prefix[1:] if prefix.startswith("/") else prefix
        # Split into command part and arg part (guard against empty/whitespace)
        parts = body.split(maxsplit=1)
        cmd_part = parts[0] if parts else ""
        arg_part = parts[1] if len(parts) > 1 else ""
        self._matches = self._engine.fuzzyMatch(cmd_part) if cmd_part else self._engine.fuzzyMatch("")
        if not self._matches:
            self._matches = []
        self._selected = 0
        self._render(arg_part)

    def _render(self, arg_part: str = "") -> None:
        lst = self.query_one("#cmd-list", Static)
        if not self._matches:
            lst.update("[dim]No matching commands. Type /help[/dim]")
            self.query_one("#cmd-help", Static).update("")
            return
        lines: list[str] = []
        for i, cmd in enumerate(self._matches):
            marker = "▸ " if i == self._selected else "  "
            name = f"/{cmd.name}"
            if i == self._selected:
                lines.append(f"{marker}[bold]{name}[/bold]  —  {cmd.description}")
            else:
                lines.append(f"{marker}{name}  —  {cmd.description}")
        lst.update("\n".join(lines))
        # Help line for selected
        sel = self._matches[self._selected]
        help_text = f"{sel.usage}\n{sel.description}"
        # If arg completions apply, append them
        arg_opts = self.argOptions(sel, arg_part)
        if arg_opts:
            help_text += "\nArgs: " + "  ".join(arg_opts[:8])
        self.query_one("#cmd-help", Static).update(help_text)

    def argOptions(self, cmd: CommandDefinition, arg_part: str) -> list[str]:
        """Return completion options for the current command's first arg."""
        if not cmd.arguments:
            return []
        arg = cmd.arguments[0]
        t = arg.get("type", "string")
        if t == "session":
            return [s.session_id[:8] for s in getSessionManager().list()]
        if t == "skill":
            return [s.name for s in getSkillRegistry().listAll()]
        return []

    def moveSelection(self, delta: int) -> None:
        if not self._matches:
            return
        self._selected = (self._selected + delta) % len(self._matches)
        self._render()

    def selectedCommand(self) -> CommandDefinition | None:
        if not self._matches or self._selected >= len(self._matches):
            return None
        return self._matches[self._selected]

    def autocompleteToken(self) -> str | None:
        """Return the command name to autocomplete (e.g. 'session switch')."""
        sel = self.selectedCommand()
        return sel.name if sel else None


class CliInput(Vertical):
    """Bottom input bar with slash command support."""

    DEFAULT_CSS = """
    CliInput { height: 3; }
    #msg-input { height: 3; border: none; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._history: list[str] = []
        self._historyIdx: int = -1
        self._sending: bool = False

    def compose(self) -> ComposeResult:
        yield Input(placeholder="> Type a message, or / for commands…", id="msg-input")

    def on_mount(self) -> None:
        self.query_one("#msg-input", Input).focus()

    @property
    def palette(self) -> CommandPalette:
        return self.screen.query_one(CommandPalette)

    @property
    def input(self) -> Input:
        return self.query_one("#msg-input", Input)

    def enableInput(self) -> None:
        self._sending = False
        self.input.disabled = False
        self.input.focus()

    def disableInput(self) -> None:
        self._sending = True
        self.input.disabled = True

    # ── Live filtering ──────────────────────────────────────────────────
    def on_input_changed(self, event: Input.Changed) -> None:
        value = event.value
        if value.startswith("/"):
            self.palette.show(value)
        else:
            if self.palette.visible:
                self.palette.hide()

    # ── Key handling for palette navigation ────────────────────────────
    def on_key(self, event: events.Key) -> None:
        if self.palette.visible:
            if event.key == "up":
                self.palette.moveSelection(-1)
                event.prevent_default()
                event.stop()
                return
            if event.key == "down":
                self.palette.moveSelection(1)
                event.prevent_default()
                event.stop()
                return
            if event.key == "tab":
                self._autocomplete()
                event.prevent_default()
                event.stop()
                return
            if event.key == "escape":
                self.palette.hide()
                event.prevent_default()
                event.stop()
                return
        # Command history with Up when input empty or at prompt
        if event.key == "up" and not self.palette.visible:
            if self._history and self._historyIdx > 0:
                self._historyIdx -= 1
                self.input.value = self._history[self._historyIdx]
                self.input.cursor_position = len(self.input.value)
                event.prevent_default()
                event.stop()
            return
        if event.key == "down" and not self.palette.visible:
            if self._historyIdx < len(self._history) - 1:
                self._historyIdx += 1
                self.input.value = self._history[self._historyIdx]
                self.input.cursor_position = len(self.input.value)
                event.prevent_default()
                event.stop()
            elif self._historyIdx == len(self._history) - 1:
                # Past the end → clear input
                self._historyIdx = len(self._history)
                self.input.value = ""
                event.prevent_default()
                event.stop()
            return

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        # If palette visible and input is a partial command, Tab-style autocomplete on Enter
        if self.palette.visible and text.startswith("/"):
            parts = text[1:].split(maxsplit=1)
            cmd_part = parts[0]
            # If the typed command part isn't a full command name, autocomplete
            sel = self.palette.selectedCommand()
            if sel and cmd_part and cmd_part != sel.name and not sel.name.startswith(cmd_part + " "):
                # Complete the command name
                self.input.value = f"/{sel.name} "
                self.input.cursor_position = len(self.input.value)
                return
        # Submit
        self.input.value = ""
        self.palette.hide()
        self._history.append(text)
        self._historyIdx = len(self._history)
        if text.startswith("/"):
            self._dispatchCommand(text)
        else:
            self._sendChat(text)

    def _autocomplete(self) -> None:
        sel = self.palette.selectedCommand()
        if sel is None:
            return
        value = self.input.value
        body = value[1:] if value.startswith("/") else value
        parts = body.split(maxsplit=1)
        cmd_part = parts[0] if parts else ""
        arg_part = parts[1] if len(parts) > 1 else ""
        # If command name is complete, complete the first argument instead
        if cmd_part == sel.name or sel.name.startswith(cmd_part + " "):
            opts = self.palette.argOptions(sel, arg_part)
            if opts:
                # Pick first option not already typed
                for opt in opts:
                    if not arg_part or opt.startswith(arg_part):
                        self.input.value = f"/{sel.name} {opt} "
                        self.input.cursor_position = len(self.input.value)
                        self.palette.show(self.input.value)
                        return
            # No arg options: just ensure trailing space
            self.input.value = f"/{sel.name} "
            self.input.cursor_position = len(self.input.value)
            self.palette.show(self.input.value)
            return
        # Otherwise complete the command name
        self.input.value = f"/{sel.name} "
        self.input.cursor_position = len(self.input.value)
        self.palette.show(self.input.value)

    def _sendChat(self, text: str) -> None:
        if self._sending:
            return
        from app.cli.widgets.conversation import ConversationView
        self.disableInput()
        try:
            cv = self.screen.query_one(ConversationView)
            cv.sendMessage(text)
        except Exception as exc:
            self.app.notify(f"Failed to send: {exc}", severity="error")
            self.enableInput()

    # ── Command dispatch (calls Runtime only) ──────────────────────────
    def _dispatchCommand(self, text: str) -> None:
        parts = text.split()
        name = parts[0][1:]  # strip /
        args = parts[1:]
        # Normalise aliases per cli.md: scheduler↔schedule, add→create, remove→delete
        if name == "scheduler":
            name = "schedule"
        if args and args[0] == "add":
            args[0] = "create"
        if args and args[0] == "remove":
            args[0] = "delete"
        sm = getSessionManager()
        try:
            if name == "help":
                self.app.action_show_help()
            elif name == "exit":
                sm.saveAll()
                self.app.exit()
            elif name == "clear":
                self.app.action_clear_conversation()
            elif name == "session":
                self._cmdSession(args, sm)
            elif name == "memory":
                self._cmdMemory(args)
            elif name in ("skill", "skills"):
                self._cmdSkill(args)
            elif name in ("schedule", "scheduler"):
                self._cmdSchedule(args)
            elif name == "workspace":
                self._cmdWorkspace()
            elif name in ("approval", "approvals"):
                self._cmdApproval(args)
            elif name == "tools":
                from app.cli.runtime import getToolRegistry
                tools = getToolRegistry().definitions()
                self.app.notify(
                    "\n".join(f"{t.name}: {t.description}" for t in tools) or "No tools",
                    title="Tools", timeout=10,
                )
            else:
                self.app.notify(
                    f"Unknown command: /{name}\nType /help for all commands.",
                    severity="warning", timeout=8,
                )
        except Exception as exc:
            self.app.notify(f"Command failed: {exc}", severity="error", timeout=8)
        finally:
            self.app._refreshSidebar()
            self.app._refreshConversation()

    def _cmdSession(self, args: list[str], sm: Any) -> None:
        if not args:
            self.app.notify("Usage: /session new|list|switch|delete", severity="warning")
            return
        sub = args[0]
        if sub == "new":
            title = " ".join(args[1:]) if len(args) > 1 else "Default"
            s = sm.new()
            s.title = title
            self.app.notify(f"Created session {s.session_id[:8]}", timeout=4)
        elif sub == "list":
            lines = [f"{s.session_id[:8]}  {s.title}" for s in sm.list()]
            self.app.notify("\n".join(lines) or "No sessions", title="Sessions", timeout=8)
        elif sub == "switch" and len(args) >= 2:
            s = sm.switch(args[1])
            self.app.notify(f"Switched to {s.title}" if s else "Not found",
                            severity="warning" if not s else "information")
        elif sub == "delete" and len(args) >= 2:
            ok = sm.delete(args[1])
            self.app.notify("Deleted" if ok else "Not found",
                            severity="warning" if not ok else "information")
        else:
            self.app.notify("Usage: /session new|list|switch <id>|delete <id>", severity="warning")

    def _cmdMemory(self, args: list[str]) -> None:
        ms = getMemoryStore()
        if not args:
            self.app.notify("Usage: /memory list|add <content>|delete <id>", severity="warning")
            return
        sub = args[0]
        if sub == "list":
            lines = [f"{m.memory_id[:8]}  {m.content}" for m in ms.list()]
            self.app.notify("\n".join(lines) or "No memories", title="Memory", timeout=8)
        elif sub == "add" and len(args) >= 2:
            m = ms.add(" ".join(args[1:]))
            self.app.notify(f"Added memory {m.memory_id[:8]}", timeout=4)
        elif sub == "delete" and len(args) >= 2:
            ms.delete(args[1])
            self.app.notify("Deleted", timeout=4)
        else:
            self.app.notify("Usage: /memory list|add <content>|delete <id>", severity="warning")

    def _cmdSkill(self, args: list[str]) -> None:
        reg = getSkillRegistry()
        if not args:
            self.app.notify("Usage: /skill list|show <name>|reload|<name> <task>", severity="warning")
            return
        if args[0] == "list":
            lines = [f"{s.name}: {s.description}" for s in reg.listAll()]
            self.app.notify("\n".join(lines) or "No skills", title="Skills", timeout=10)
        elif args[0] == "reload":
            # Re-scan skills/ directory (Runtime owns loading; CLI just triggers rescan)
            reg._scan()  # noqa: SLF001 — no public rescan API; minimal-invasive
            self.app.notify(f"Reloaded {len(reg.listAll())} skills", timeout=4)
        elif args[0] == "show" and len(args) >= 2:
            s = reg.get(args[1])
            self.app.notify(s.toContextBlock() if s else "Not found",
                            title=args[1], timeout=12)
        else:
            # /skill <name> <task...>
            skill_name = args[0]
            task = " ".join(args[1:])
            from app.cli.runtime import getChatService
            self.disableInput()
            from app.cli.widgets.conversation import ConversationView
            cv = self.screen.query_one(ConversationView)
            cv.sendMessageWithSkill(task, skill_name)

    def _cmdSchedule(self, args: list[str]) -> None:
        sched = getSchedulerManager()
        if not args:
            self.app.notify("Usage: /schedule list|create <n> <cron> <prompt>|delete <id>|trigger <id>",
                            severity="warning")
            return
        sub = args[0]
        if sub == "list":
            lines = [f"[{'✓' if t.enabled else '✗'}] {t.task_id[:8]} {t.name} {t.cron_expression}"
                     for t in sched.listTasks()]
            self.app.notify("\n".join(lines) or "No tasks", title="Scheduler", timeout=10)
        elif sub == "create" and len(args) >= 4:
            sm = getSessionManager()
            cur = sm.current()
            if cur is None:
                self.app.notify("No active session", severity="warning")
                return
            t = sched.createTask(cur.session_id, args[1], " ".join(args[3:]), args[2].replace("_", " "))
            self.app.notify(f"Created task {t.task_id[:8]}", timeout=4)
        elif sub == "delete" and len(args) >= 2:
            ok = sched.deleteTask(args[1])
            self.app.notify("Deleted" if ok else "Not found",
                            severity="warning" if not ok else "information")
        elif sub == "trigger" and len(args) >= 2:
            ok = sched.triggerTask(args[1])
            self.app.notify("Triggered" if ok else "Not found",
                            severity="warning" if not ok else "information")
        else:
            self.app.notify("Usage: /schedule list|create|delete|trigger", severity="warning")

    def _cmdWorkspace(self) -> None:
        wm = getWorkspaceManager()
        cur = getSessionManager().current()
        if cur is None:
            self.app.notify("No active session", severity="warning")
            return
        ws = wm.getWorkspace(cur.session_id)
        self.app.notify(str(ws.root_path) if ws else "No workspace set",
                        title="Workspace", timeout=8)

    def _cmdApproval(self, args: list[str]) -> None:
        from app.cli.runtime import getApprovalManager
        am = getApprovalManager()
        if not args:
            self.app.notify("Usage: /approval list|approve <id>|reject <id>", severity="warning")
            return
        sub = args[0]
        if sub == "list":
            lines = [f"{a.approval_id[:8]}  {a.tool_name}  [{a.status}]" for a in am.listPending()]
            self.app.notify("\n".join(lines) or "No pending approvals",
                            title="Approvals", timeout=10)
        elif sub == "approve" and len(args) >= 2:
            a = am.approve(args[1])
            self.app.notify(f"Approved {a.approval_id[:8]}" if a else "Not found",
                            severity="warning" if not a else "information")
        elif sub == "reject" and len(args) >= 2:
            a = am.reject(args[1])
            self.app.notify(f"Rejected {a.approval_id[:8]}" if a else "Not found",
                            severity="warning" if not a else "information")
        else:
            self.app.notify("Usage: /approval list|approve <id>|reject <id>", severity="warning")
