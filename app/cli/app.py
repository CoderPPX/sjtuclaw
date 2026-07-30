"""SJTUClaw Textual CLI - the presentation layer over the Runtime.

Architecture is Runtime-first: this app only renders Runtime state, forwards
user input to Runtime APIs, and reacts to Runtime events. No business logic
lives here. Chat runs via AgentRuntime.runStream in a worker thread; slash
commands via the Runtime CommandRegistry; approvals via ApprovalManager
(interactive=False, so approvals arrive as events the TUI renders).

Layout:
  Floating masthead · Asymmetric transcript · Command palette · Input island
"""

from __future__ import annotations

import json
import os
from time import monotonic
from typing import Any

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from agent.runtime.StreamEvents import (
    ApprovalAutoApprovedEvent, ApprovalRequiredEvent, AssistantDeltaEvent,
    AssistantDoneEvent, StatusEvent, ToolCallEvent, ToolResultEvent,
)
from app.cli.widgets import (
    BottomArea, CommandPalette, ConversationLog, InputBar,
    CYAN, EMBER, GOLD, INK, MUTED, PANEL, PANEL_RAISED, PAPER, PETROL, SHELL,
)



# ── Runtime → UI messages (posted from the runStream worker thread) ─────────


class AssistantDelta(Message):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class ToolCallMsg(Message):
    def __init__(self, tool_name: str, arguments: dict) -> None:
        super().__init__()
        self.tool_name = tool_name
        self.arguments = arguments


class ToolResultMsg(Message):
    def __init__(self, tool_name: str, result: str, is_error: bool) -> None:
        super().__init__()
        self.tool_name = tool_name
        self.result = result
        self.is_error = is_error


class StatusMsg(Message):
    def __init__(self, status: str) -> None:
        super().__init__()
        self.status = status


class ApprovalRequiredMsg(Message):
    def __init__(self, approval_id: str, tool_name: str,
                 arguments: dict, risk_hint: str) -> None:
        super().__init__()
        self.approval_id = approval_id
        self.tool_name = tool_name
        self.arguments = arguments
        self.risk_hint = risk_hint


class AutoApprovedMsg(Message):
    def __init__(self, tool_name: str, reason: str) -> None:
        super().__init__()
        self.tool_name = tool_name
        self.reason = reason


class ChatFinishedMsg(Message):
    pass


class ChatErrorMsg(Message):
    def __init__(self, detail: str) -> None:
        super().__init__()
        self.detail = detail


# ── Approval modal ──────────────────────────────────────────────────────────


class ApprovalModal(ModalScreen):
    """Blocking approval prompt. The runStream worker is parked in
    waitForDecision while this is up; choosing an option writes the decision
    to the ApprovalManager (file store), which the worker's next poll reads."""

    BINDINGS = [
        Binding("y", "approve", "Approve"),
        Binding("n,escape", "reject", "Reject"),
        Binding("ctrl+c", "abort", "Abort"),
    ]

    def __init__(self, approval_id: str, tool_name: str,
                 arguments: dict, risk_hint: str, on_decision, on_abort) -> None:
        super().__init__()
        self._approval_id = approval_id
        self._tool_name = tool_name
        self._arguments = arguments
        self._risk_hint = risk_hint
        self._on_decision = on_decision
        self._on_abort = on_abort

    def compose(self) -> ComposeResult:
        args = json.dumps(self._arguments, ensure_ascii=False, indent=2)
        if len(args) > 800:
            args = args[:800] + "\n…"
        children = [
            Static(
                Text("SECURITY GATE  /  ACTION REQUIRED", style=f"{EMBER} bold"),
                id="approval-eyebrow",
            ),
            Static(Text(self._tool_name, style=f"{PAPER} bold"), id="approval-tool"),
            Static(Text(args, style=CYAN), id="approval-arguments"),
        ]
        if self._risk_hint:
            children.append(Static(
                Text(f"RISK  /  {self._risk_hint}", style=EMBER),
                id="approval-risk",
            ))
        children.append(Horizontal(
            Button("APPROVE  Y", id="approve"),
            Button("REJECT  N", id="reject"),
            id="approval-actions",
        ))
        yield Container(*children, id="approval-modal")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self._decide(event.button.id == "approve")

    def action_approve(self) -> None:
        self._decide(True)

    def action_reject(self) -> None:
        self._decide(False)

    def action_abort(self) -> None:
        self._on_abort()
        self.dismiss(None)

    def _decide(self, approved: bool) -> None:
        self._on_decision(self._approval_id, approved, self._tool_name)
        self.dismiss(None)


# ── The app ─────────────────────────────────────────────────────────────────


CSS = f"""
Screen {{
    background: {INK};
    color: {PAPER};
}}
#header {{
    height: 3;
    dock: top;
    margin: 1 2 0 2;
    padding: 0 1;
    background: {PANEL};
    border: round {SHELL};
}}
#brand {{
    width: 17;
    content-align: left middle;
    color: {PETROL};
    text-style: bold;
}}
#header-context {{
    width: 1fr;
    content-align: left middle;
    color: {PAPER};
    text-overflow: ellipsis;
}}
#header-model {{
    width: auto;
    max-width: 30;
    padding: 0 1;
    content-align: right middle;
    color: {CYAN};
    text-style: bold;
}}
#conversation {{
    padding: 1 3 1 3;
    scrollbar-size: 1 1;
    scrollbar-color: {PETROL} {PANEL};
    scrollbar-color-hover: {CYAN} {PANEL};
}}
.welcome-shell {{
    height: auto;
    margin: 1 4 1 0;
    padding: 0;
    color: {PAPER};
}}
.message-shell {{
    height: auto;
    margin: 1 1 0 1;
    padding: 0;
    background: {PANEL};
    border: round {SHELL};
}}
.user-message {{
    margin-left: 8;
    background: #0c191a;
}}
.assistant-message {{
    margin-right: 6;
}}
.tool-message, .result-message {{
    margin-left: 3;
    margin-right: 3;
    background: #111720;
}}
.tool-chain-message {{
    height: auto;
    margin: 1 3 0 3;
    padding: 0 1;
    background: #101923;
    border: round {SHELL};
    color: {PAPER};
}}
.tool-chain-message:focus {{
    border: round {PETROL};
}}
.tool-chain-body {{
    padding: 1 0 0 0;
}}
.error-message {{
    margin-left: 3;
    margin-right: 3;
    background: #1b1012;
}}
.system-message {{
    height: auto;
    margin: 1 3 0 3;
    padding: 0 1;
    color: {MUTED};
}}
BottomArea {{
    padding: 0 2 1 2;
    background: {INK};
}}
#palette {{
    height: 0;
    max-height: 10;
    margin: 0 0 1 0;
    padding: 1 2;
    background: {PANEL_RAISED};
    border: round {SHELL};
    color: {PAPER};
}}
#status-row {{
    height: 1;
    margin: 0 1;
}}
#status {{
    width: 18;
    color: {PETROL};
    text-style: bold;
}}
#key-hints {{
    width: 1fr;
    content-align: right middle;
    color: {MUTED};
}}
#input-bar {{
    height: 3;
    margin-top: 1;
    padding: 0 1;
    background: {PANEL_RAISED};
    border: round {SHELL};
}}
#input-bar:focus-within {{
    border: round {PETROL};
    background: #101d25;
}}
#prompt-glyph {{
    width: 4;
    padding: 0 0 0 1;
    content-align: left middle;
    color: {PETROL};
}}
#send-hint {{
    width: 10;
    content-align: right middle;
    color: {MUTED};
}}
#msg-input {{
    height: 1;
    padding: 0;
    margin: 0;
    border: none;
    background: transparent;
    color: {PAPER};
}}
#msg-input:focus {{
    border: none;
    background: transparent;
}}
Input > .input--placeholder {{
    color: {MUTED};
}}
ApprovalModal {{
    align: center middle;
    background: #03060a 88%;
}}
#approval-modal {{
    width: 76;
    max-width: 92%;
    height: auto;
    max-height: 86%;
    background: {PANEL_RAISED};
    border: heavy {EMBER};
    padding: 1 2 2 2;
}}
#approval-eyebrow {{
    height: 2;
    color: {EMBER};
}}
#approval-tool {{
    height: 2;
    color: {PAPER};
    text-style: bold;
}}
#approval-arguments {{
    height: auto;
    max-height: 18;
    padding: 1 2;
    background: {PANEL};
    border-left: thick {CYAN};
    color: {CYAN};
}}
#approval-risk {{
    height: auto;
    margin-top: 1;
    padding: 1;
    background: #241416;
    color: {EMBER};
}}
#approval-actions {{
    height: 4;
    align-horizontal: right;
    padding-top: 1;
}}
#approval-actions Button {{
    min-width: 16;
    margin-left: 1;
    border: none;
    text-style: bold;
}}
#approve {{
    background: {PETROL};
    color: {INK};
}}
#approve:hover, #approve:focus {{
    background: {CYAN};
    color: {INK};
}}
#reject {{
    background: {PANEL};
    color: {EMBER};
    border: tall {EMBER};
}}
#reject:hover, #reject:focus {{
    background: #2b1518;
    color: {PAPER};
}}
"""


class SjtuclawApp(App):
    """A single-column chat CLI over the Runtime."""

    CSS = CSS
    TITLE = "SJTUClaw"

    BINDINGS = [
        Binding("ctrl+n", "new_session", "New session"),
        Binding("ctrl+l", "clear_conversation", "Clear"),
        Binding("ctrl+o", "toggle_tool_calls", "Toggle tools"),
        Binding("f1", "help", "Help"),
        Binding("ctrl+c", "quit", "Abort / Quit"),
        Binding("up", "palette_up", show=False, priority=True),
        Binding("down", "palette_down", show=False, priority=True),
        Binding("tab", "palette_accept", show=False, priority=True),
    ]

    def __init__(
        self,
        session_id: str,
        workspace: str,
        runtime_bundle,
        default_session_name: str = "CLI",
    ) -> None:
        super().__init__()
        self.session_id = session_id
        self.workspace = workspace
        self.default_session_name = default_session_name
        b = runtime_bundle
        self.runtime = b["runtime"]
        self.session_manager = b["session_manager"]
        self.approval_manager = b["approval_manager"]
        self.command_registry = b["command_registry"]
        self.intent_executor = b["intent_executor"]
        self.scheduler_manager = b.get("scheduler_manager")
        self.memory_store = b.get("memory_store")
        self.skill_registry = b.get("skill_registry")
        self.workspace_manager = b.get("workspace_manager")
        self.model_name = b.get("model_name", "?")
        self._current_bubble = None
        self._chat_running = False
        self._status = "idle"
        self._abort_requested = False
        self._last_ctrl_c_at = 0.0
        self._ctrl_c_exit_window = 1.5

    # ── layout ──────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Horizontal(
            Static("◈  SJTUCLAW", id="brand"),
            Static("", id="header-context"),
            Static("", id="header-model"),
            id="header",
        )
        yield ConversationLog(id="conversation")
        yield BottomArea()

    def on_mount(self) -> None:
        if self.session_id:
            session = self.session_manager.loadOrGet(self.session_id)
            if session is not None:
                self._apply_approval_mode(session.approval_mode)
        self._refresh_header()
        self._refresh_status()
        self.query_one("#msg-input", Input).focus()
        self.conversation.add_welcome(
            self.workspace,
            self.model_name,
            self.approval_manager.permission_mode,
        )
        if not self.session_id:
            self.conversation.add_system(
                "No session selected. Use /session list, then "
                "/session switch <name> (or /session switch --id <id>)."
            )

    @property
    def conversation(self) -> ConversationLog:
        return self.query_one("#conversation", ConversationLog)

    @property
    def palette(self) -> CommandPalette:
        return self.query_one("#palette", CommandPalette)

    @property
    def input_bar(self) -> InputBar:
        return self.query_one("#input-bar", InputBar)

    def _session_title(self) -> str:
        if not self.session_id:
            return "-"
        session = self.session_manager.loadOrGet(self.session_id)
        return session.title if session else "-"

    def _refresh_header(self) -> None:
        try:
            context = Text()
            context.append("SESSION  ", style=MUTED)
            context.append(self._session_title(), style=PAPER)
            model = Text()
            model.append("● ", style=PETROL)
            model.append(str(self.model_name).upper(), style=CYAN)
            self.query_one("#header-context", Static).update(context)
            self.query_one("#header-model", Static).update(model)
        except Exception:
            pass

    def _refresh_status(self) -> None:
        try:
            states = {
                "idle": ("●", "READY", PETROL),
                "streaming": ("◌", "THINKING", CYAN),
                "approval": ("◆", "REVIEW", GOLD),
            }
            glyph, label, color = states.get(
                self._status,
                ("◇", self._status.upper(), MUTED),
            )
            status = Text()
            status.append(f"{glyph} ", style=f"bold {color}")
            status.append(label, style=f"bold {color}")
            self.query_one("#status", Static).update(status)
        except Exception:
            pass

    # ── chat streaming ──────────────────────────────────────────────────

    def send_chat(self, text: str, skill_name: str | None = None) -> None:
        if self._chat_running or not text.strip():
            return
        if not self.session_id:
            self.conversation.add_error(
                "No active session. Use /session switch <name> or /session new first."
            )
            return
        self._reset_abort_request()
        self._chat_running = True
        self._status = "streaming"
        self._refresh_status()
        try:
            self.query_one("#msg-input", Input).disabled = True
        except Exception:
            pass
        self.conversation.add_user(text)
        self._current_bubble = self.conversation.begin_assistant()
        self._run_chat(text, skill_name)

    @work(thread=True, exclusive=True)
    def _run_chat(self, message: str, skill_name: str | None = None) -> None:
        try:
            self.runtime.runStream(
                self.session_id, message, self._on_event, skill_name=skill_name,
            )
        except Exception as e:
            self.post_message(ChatErrorMsg(detail=str(e)))
        finally:
            self.post_message(ChatFinishedMsg())

    def _on_event(self, ev) -> None:
        """Runtime event callback (runs in the worker thread). Posts UI messages."""
        if isinstance(ev, AssistantDeltaEvent):
            self.post_message(AssistantDelta(ev.text))
        elif isinstance(ev, ToolCallEvent):
            self.post_message(ToolCallMsg(ev.tool_name, ev.arguments))
        elif isinstance(ev, ToolResultEvent):
            self.post_message(ToolResultMsg(ev.tool_name, ev.result, ev.is_error))
        elif isinstance(ev, StatusEvent):
            self.post_message(StatusMsg(ev.status))
        elif isinstance(ev, ApprovalRequiredEvent):
            self.post_message(ApprovalRequiredMsg(
                ev.approval_id, ev.tool_name, ev.arguments, ev.risk_hint))
        elif isinstance(ev, ApprovalAutoApprovedEvent):
            self.post_message(AutoApprovedMsg(ev.tool_name, ev.reason))
        elif isinstance(ev, AssistantDoneEvent):
            pass  # deltas already rendered

    # ── UI message handlers (main thread) ───────────────────────────────

    def on_assistant_delta(self, msg: AssistantDelta) -> None:
        if self._current_bubble is None:
            self._current_bubble = self.conversation.begin_assistant()
        self._current_bubble.append(msg.text)

    def on_tool_call_msg(self, msg: ToolCallMsg) -> None:
        self._current_bubble = None  # next assistant text starts a new bubble
        self.conversation.add_tool_call(msg.tool_name, msg.arguments)

    def on_tool_result_msg(self, msg: ToolResultMsg) -> None:
        self.conversation.add_tool_result(msg.tool_name, msg.result, msg.is_error)

    def on_status_msg(self, msg: StatusMsg) -> None:
        self._status = msg.status.lower()
        self._refresh_status()

    def on_auto_approved_msg(self, msg: AutoApprovedMsg) -> None:
        self.conversation.add_system(f"✓ auto-approved {msg.tool_name}: {msg.reason}")

    def on_approval_required_msg(self, msg: ApprovalRequiredMsg) -> None:
        self._status = "approval"
        self._refresh_status()
        self.push_screen(ApprovalModal(
            msg.approval_id, msg.tool_name, msg.arguments, msg.risk_hint,
            self._resolve_approval, self._abort_or_quit,
        ))

    def _resolve_approval(self, approval_id: str, approved: bool, tool_name: str) -> None:
        if approved:
            self.approval_manager.approve(approval_id)
            self.conversation.add_system(f"✓ approved {tool_name}")
        else:
            self.approval_manager.reject(approval_id, "rejected by user")
            self.conversation.add_system(f"✗ rejected {tool_name}")

    def on_chat_finished_msg(self, msg: ChatFinishedMsg) -> None:
        self._chat_running = False
        self._reset_abort_request()
        self._status = "idle"
        self._refresh_status()
        try:
            self.query_one("#msg-input", Input).disabled = False
            self.query_one("#msg-input", Input).focus()
        except Exception:
            pass

    def on_chat_error_msg(self, msg: ChatErrorMsg) -> None:
        self.conversation.add_error(msg.detail)

    # ── input + command completion ──────────────────────────────────────

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "msg-input":
            return
        # Defer the palette refresh out of the Input's reactive callback to
        # avoid a re-entrant layout pass (None-visual render error).
        self.call_after_refresh(self._refresh_palette, event.value)

    def _refresh_palette(self, v: str) -> None:
        if v.startswith("/"):
            res = self.command_registry.complete(v, len(v))
            items = [self._completion_item(c) for c in res.items]
            self.palette.set_items(items, res.replace_from)
        else:
            self.palette.hide()

    def _completion_item(self, completion) -> dict[str, Any]:
        # Completion is a dataclass-like with label/insert/detail.
        return {
            "label": getattr(completion, "label", ""),
            "insert": getattr(completion, "insert", ""),
            "detail": getattr(completion, "detail", ""),
        }

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "msg-input":
            return
        text = event.value.strip()
        if not text:
            return
        if self._chat_running:
            return
        self.input_bar.clear()
        self.palette.hide()
        if text.startswith("/"):
            self._dispatch_command(text)
        else:
            self.send_chat(text)

    # ── palette key actions ─────────────────────────────────────────────

    def action_palette_up(self) -> None:
        if self.palette.visible():
            self.palette.move(-1)

    def action_palette_down(self) -> None:
        if self.palette.visible():
            self.palette.move(1)

    def action_palette_accept(self) -> None:
        if self.palette.visible():
            new = self.palette.accept(self.input_bar.value)
            if new is not None:
                self.input_bar.set_value(new)
                # re-run completion at the new position
                v = self.input_bar.value
                res = self.command_registry.complete(v, len(v))
                items = [self._completion_item(c) for c in res.items]
                self.palette.set_items(items, res.replace_from)

    # ── command dispatch ────────────────────────────────────────────────

    def _dispatch_command(self, text: str) -> None:
        try:
            outcome = self.command_registry.dispatch(text, self.session_id)
        except Exception as e:
            self.conversation.add_error(f"command failed: {e}")
            return

        if outcome.kind == "error":
            self.conversation.add_error(outcome.message or "unknown command error")
            return

        if outcome.kind == "intent" and outcome.intent is not None:
            self._fulfill_intent(outcome.intent)
            return

        if outcome.kind == "result":
            r = outcome.result or {}
            lines = r.get("lines", []) or []
            title = r.get("title")
            if title:
                self.conversation.add_system(f"── {title} ──")
            for ln in lines:
                self.conversation.add_system(str(ln))

    def _fulfill_intent(self, intent) -> None:
        k = intent.kind

        if k == "exit":
            # /exit in the CLI quits the app (in the web UI it's a no-op message).
            self.exit()
            return

        if k == "create_session":
            ws = getattr(intent, "workspace", None) or self.workspace or os.getcwd()
            name = getattr(intent, "name", None) or self.default_session_name
            try:
                self._create_session(ws, name)
            except Exception as e:
                self.conversation.add_error(str(e))
            return

        if k == "skill_run":
            task = getattr(intent, "task", "")
            skill_name = getattr(intent, "skill_name", "")
            self.conversation.add_user(f"[skill: {skill_name}] {task}")
            self.send_chat(task, skill_name=skill_name)
            return

        if self.intent_executor.canFulfill(k):
            result = self.intent_executor.fulfill(
                intent, owner_id=self.session_id, owner_type="session",
            )
            if result.kind == "error":
                self.conversation.add_error(result.message)
                return
            r = result.result or {}
            for ln in r.get("lines", []) or []:
                self.conversation.add_system(str(ln))
            if k == "switch_session" and r.get("session_id"):
                self.session_id = r["session_id"]
                self._reload_conversation()
            elif k == "delete_session" and r.get("session_id") == self.session_id:
                deleted_lines = list(r.get("lines", []) or [])
                self.session_id = ""
                self._apply_approval_mode("ask")
                self.conversation.clear_all()
                self.conversation.add_system(
                    "Deleted active session: " + " · ".join(str(x) for x in deleted_lines)
                )
                self.conversation.add_system(
                    "No session selected. Use /session list, then /session switch <name>."
                )
            self._refresh_header()
            return

        self.conversation.add_error(f"unhandled command intent: {k}")

    def _create_session(self, ws: str, name: str) -> None:
        session = self.session_manager.new(workspace_path=ws, title=name)
        if self.workspace_manager:
            self.workspace_manager.ensureBound(session.session_id, ws)
        self.session_id = session.session_id
        self.workspace = ws
        self._apply_approval_mode(session.approval_mode)
        self.conversation.clear_all()
        self.conversation.add_system(
            f"new session {self.session_id[:8]} @ {ws}"
            f" · approval {self.approval_manager.permission_mode}"
        )
        self._refresh_header()

    def _apply_approval_mode(self, mode: str) -> None:
        """Activate a session's persisted approval mode immediately."""
        try:
            self.approval_manager.setPermissionMode(mode)
        except ValueError:
            self.approval_manager.setPermissionMode("ask")

    def _reload_conversation(self) -> None:
        self.conversation.clear_all()
        session = self.session_manager.loadOrGet(self.session_id)
        if session is None:
            return
        self.workspace = session.workspace_path
        self._apply_approval_mode(session.approval_mode)
        for m in session.conversation.getMessages():
            t = getattr(m, "_type", None) or getattr(m, "role", "")
            if t == "user":
                self.conversation.add_user(str(getattr(m, "content", "")))
            elif t == "assistant":
                bubble = self.conversation.begin_assistant()
                bubble.append(str(getattr(m, "content", "")))
            elif t == "tool_call":
                self.conversation.add_tool_call(
                    getattr(m, "tool_name", "?"),
                    getattr(m, "arguments", {}) or {},
                )
            elif t == "tool_result":
                self.conversation.add_tool_result(
                    getattr(m, "tool_name", "?"),
                    str(getattr(m, "result", getattr(m, "content", ""))),
                    bool(getattr(m, "is_error", False)),
                )
        self.conversation.add_system(
            f"switched to session {self.session_id[:8]}"
            f" · approval {self.approval_manager.permission_mode}"
        )
        self._refresh_header()

    # ── app-wide actions ────────────────────────────────────────────────

    def _reset_abort_request(self) -> None:
        self._abort_requested = False
        self._last_ctrl_c_at = 0.0

    def _abort_or_quit(self) -> None:
        if not self._chat_running or not self.session_id:
            self.exit()
            return

        now = monotonic()
        if self._abort_requested and now - self._last_ctrl_c_at <= self._ctrl_c_exit_window:
            self.exit()
            return

        self._abort_requested = True
        self._last_ctrl_c_at = now
        self.runtime.abort(self.session_id)
        self._status = "aborting"
        self._refresh_status()
        self.conversation.add_system(
            "Abort requested. Press Ctrl+C again within 1.5s to quit."
        )

    def action_quit(self) -> None:
        self._abort_or_quit()

    def action_new_session(self) -> None:
        if self._chat_running:
            self.conversation.add_system("finish or abort the current run first.")
            return
        self._create_session(
            self.workspace or os.getcwd(),
            self.default_session_name,
        )

    def action_clear_conversation(self) -> None:
        self.conversation.clear_all()

    def action_toggle_tool_calls(self) -> None:
        self.conversation.toggle_tool_chains()

    def action_help(self) -> None:
        self.conversation.add_system("── commands ──")
        for ci in self.command_registry.listCommands():
            if ci.hidden:
                continue
            params = " ".join((p.flag or p.name) for p in ci.params)
            self.conversation.add_system(f"/{ci.name} {params}".strip())
        self.conversation.add_system(
            "── keys ──  Ctrl+N new · Ctrl+L clear · Ctrl+O tools · F1 help · Ctrl+C abort/quit · "
            "/ commands · Tab complete"
        )
