"""Input area: multiline TextArea + non-modal command palette + Ctrl+P overlay."""

from __future__ import annotations

from typing import Any

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, ListView, ListItem, Static, TextArea

from app.cli.command_registry import CommandDefinition, CompletionEngine, loadRuntimeCommands
from app.cli.runtime import (
    getMemoryStore, getSchedulerManager, getSessionManager, getSkillRegistry,
)
from app.cli.widgets.log_bus import log


class CommandPalette(Static):
    """Floating, non-modal command completion panel. Renders as a single
    Static text block (containers can't render their own content)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._engine = CompletionEngine(loadRuntimeCommands())
        self._matches: list[CommandDefinition] = []
        self._selected: int = 0
        self._curArgPart: str = ""

    def show(self, prefix: str) -> None:
        self._compute(prefix)
        self.add_class("visible")

    def hide(self) -> None:
        self.remove_class("visible")
        self._matches = []
        self._selected = 0
        self.update("")

    @property
    def isOpen(self) -> bool:
        return self.has_class("visible")

    def _compute(self, prefix: str) -> None:
        body = prefix[1:] if prefix.startswith("/") else prefix
        parts = body.split(maxsplit=1)
        cmd_part = parts[0] if parts else ""
        self._curArgPart = parts[1] if len(parts) > 1 else ""
        self._matches = self._engine.fuzzyMatch(cmd_part) if cmd_part else self._engine.fuzzyMatch("")
        self._selected = 0
        self._renderPalette()

    def _renderPalette(self) -> None:
        if not self._matches:
            self.update("[dim]No matching commands. Type /help[/dim]")
            return
        lines: list[str] = []
        for i, cmd in enumerate(self._matches):
            marker = "▸ " if i == self._selected else "  "
            name = f"/{cmd.name}"
            if i == self._selected:
                lines.append(f"{marker}[bold]{name}[/bold]  —  {cmd.description}")
            else:
                lines.append(f"{marker}{name}  —  {cmd.description}")
        sel = self._matches[self._selected]
        help_text = f"\n[dim]{sel.usage} — {sel.description}[/dim]"
        opts = self.argOptions(sel, self._curArgPart)
        if opts:
            help_text += "\n[dim]Args: " + "  ".join(opts[:8]) + "[/dim]"
        self.update("\n".join(lines) + help_text)

    def argOptions(self, cmd: CommandDefinition, arg_part: str) -> list[str]:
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
        self._renderPalette()

    def selectedCommand(self) -> CommandDefinition | None:
        if not self._matches or self._selected >= len(self._matches):
            return None
        return self._matches[self._selected]


class ChatInput(TextArea):
    """Multiline input. Enter sends, Shift+Enter inserts newline."""

    BINDINGS = [
        Binding("enter", "send", "Send", show=False),
    ]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._history: list[str] = []
        self._historyIdx: int = -1

    def action_send(self) -> None:
        text = self.text.strip()
        if not text:
            return
        # If palette visible and input is a partial command, autocomplete on Enter
        owner = self.ownerInput
        if owner is not None and owner.palette.isOpen and text.startswith("/"):
            sel = owner.palette.selectedCommand()
            parts = text[1:].split(maxsplit=1)
            cmd_part = parts[0] if parts else ""
            if sel and cmd_part and cmd_part != sel.name and not sel.name.startswith(cmd_part + " "):
                self.text = f"/{sel.name} "
                self.action_cursor_line_end()
                return
        # Submit
        self.text = ""
        if owner is not None:
            owner.palette.hide()
        self._history.append(text)
        self._historyIdx = len(self._history)
        if owner is not None:
            owner.dispatchSubmit(text)

    def on_key(self, event: events.Key) -> None:
        # Enter sends (Shift+Enter falls through to default newline)
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            self.action_send()
            return
        owner = self.ownerInput
        if owner is not None and owner.palette.isOpen:
            if event.key == "up":
                owner.palette.moveSelection(-1)
                event.prevent_default()
                event.stop()
                return
            if event.key == "down":
                owner.palette.moveSelection(1)
                event.prevent_default()
                event.stop()
                return
            if event.key == "tab":
                owner.autocomplete()
                event.prevent_default()
                event.stop()
                return
            if event.key == "escape":
                owner.palette.hide()
                event.prevent_default()
                event.stop()
                return
        # Command history
        if owner is not None and not owner.palette.isOpen:
            if event.key == "up":
                if self._history and self._historyIdx > 0:
                    self._historyIdx -= 1
                    self.text = self._history[self._historyIdx]
                    self.action_cursor_line_end()
                    event.prevent_default()
                    event.stop()
                return
            if event.key == "down":
                if self._historyIdx < len(self._history) - 1:
                    self._historyIdx += 1
                    self.text = self._history[self._historyIdx]
                    self.action_cursor_line_end()
                    event.prevent_default()
                    event.stop()
                elif self._historyIdx == len(self._history) - 1:
                    self._historyIdx = len(self._history)
                    self.text = ""
                    event.prevent_default()
                    event.stop()
                return

    @property
    def ownerInput(self) -> "InputArea | None":
        try:
            return self.app.screen.query_one(InputArea)
        except Exception:
            return None


class InputArea(Vertical):
    """Bottom input area: prompt + multiline input + command palette overlay."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="chat-input-row"):
            yield Static(">", id="chat-prompt")
            yield ChatInput(id="chat-input", soft_wrap=True, show_line_numbers=False)
        yield CommandPalette(id="cmd-palette")

    def on_mount(self) -> None:
        self.query_one(ChatInput).focus()

    @property
    def palette(self) -> CommandPalette:
        return self.query_one(CommandPalette)

    @property
    def chatInput(self) -> ChatInput:
        return self.query_one(ChatInput)

    def enableInput(self) -> None:
        self.chatInput.disabled = False
        self.chatInput.focus()

    def disableInput(self) -> None:
        self.chatInput.disabled = True

    # ── Live filtering as user types ───────────────────────────────────
    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == "chat-input":
            value = self.chatInput.text
            # Only react when the current line starts with "/"
            line = value.splitlines()[-1] if value else ""
            if line.startswith("/"):
                self.palette.show(line)
            else:
                if self.palette.isOpen:
                    self.palette.hide()

    def autocomplete(self) -> None:
        sel = self.palette.selectedCommand()
        if sel is None:
            return
        value = self.chatInput.text
        line = value.splitlines()[-1] if value else ""
        body = line[1:] if line.startswith("/") else line
        parts = body.split(maxsplit=1)
        cmd_part = parts[0] if parts else ""
        arg_part = parts[1] if len(parts) > 1 else ""
        if cmd_part == sel.name or sel.name.startswith(cmd_part + " "):
            opts = self.palette.argOptions(sel, arg_part)
            if opts:
                for opt in opts:
                    if not arg_part or opt.startswith(arg_part):
                        self._setLine(f"/{sel.name} {opt} ")
                        self.palette.show(self._currentLine())
                        return
            self._setLine(f"/{sel.name} ")
            self.palette.show(self._currentLine())
            return
        self._setLine(f"/{sel.name} ")
        self.palette.show(self._currentLine())

    def _currentLine(self) -> str:
        v = self.chatInput.text
        return v.splitlines()[-1] if v else ""

    def _setLine(self, line: str) -> None:
        # Replace the last line with `line`
        text = self.chatInput.text
        if "\n" in text:
            head = text.rsplit("\n", 1)[0]
            self.chatInput.text = head + "\n" + line
        else:
            self.chatInput.text = line
        self.chatInput.action_cursor_line_end()

    # ── Submit dispatch ─────────────────────────────────────────────────
    def dispatchSubmit(self, text: str) -> None:
        log(f"submit: {text[:60]}")
        if text.startswith("/"):
            self._dispatchCommand(text)
        else:
            self._sendChat(text)

    def _sendChat(self, text: str) -> None:
        from app.cli.widgets.conversation import ConversationView
        self.disableInput()
        try:
            cv = self.app.screen.query_one(ConversationView)
            cv.sendMessage(text)
        except Exception as exc:
            self.app.notify(f"Failed to send: {exc}", severity="error")
            self.enableInput()

    # ── Command dispatch (calls Runtime only) ──────────────────────────
    def _dispatchCommand(self, text: str) -> None:
        parts = text.split()
        name = parts[0][1:]
        args = parts[1:]
        if name == "scheduler":
            name = "schedule"
        # add/remove aliases only apply to schedule commands
        if name == "schedule" and args:
            if args[0] == "add":
                args[0] = "create"
            elif args[0] == "remove":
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
            log(f"cmd error: {exc}")
        finally:
            self.app._refreshSidebar()
            self.app._refreshConversation()

    def _cmdSession(self, args: list[str], sm: Any) -> None:
        if not args:
            self.app.notify("Usage: /session new|list|switch|rename|delete", severity="warning")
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
        elif sub == "rename" and len(args) >= 3:
            ok = sm.renameSession(args[1], " ".join(args[2:]))
            self.app.notify("Renamed" if ok else "Duplicate name or not found",
                            severity="warning" if not ok else "information")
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
            reg._scan()  # noqa: SLF001 — minimal-invasive rescan
            self.app.notify(f"Reloaded {len(reg.listAll())} skills", timeout=4)
        elif args[0] == "show" and len(args) >= 2:
            s = reg.get(args[1])
            self.app.notify(s.toContextBlock() if s else "Not found", title=args[1], timeout=12)
        else:
            skill_name = args[0]
            task = " ".join(args[1:])
            from app.cli.runtime import getChatService
            self.disableInput()
            from app.cli.widgets.conversation import ConversationView
            cv = self.app.query_one(ConversationView)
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
            self.app.notify("\n".join(lines) or "No pending approvals", title="Approvals", timeout=10)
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
