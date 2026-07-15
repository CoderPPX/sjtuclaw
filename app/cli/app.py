"""SJTUClaw Textual CLI - the presentation layer over the Runtime.

Architecture is Runtime-first: this app only renders Runtime state, forwards
user input to Runtime APIs, and reacts to Runtime events. No business logic
lives here. Chat runs via AgentRuntime.runStream in a worker thread; slash
commands via the Runtime CommandRegistry; approvals via ApprovalManager
(interactive=False, so approvals arrive as events the TUI renders).

Layout (Claude Code / Codex style - single column):
  Header (brand · provider · session) · Conversation · [palette] · Status | Input
"""

from __future__ import annotations

import json
import os
from typing import Any

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from agent.runtime.StreamEvents import (
    ApprovalAutoApprovedEvent, ApprovalRequiredEvent, AssistantDeltaEvent,
    AssistantDoneEvent, StatusEvent, ToolCallEvent, ToolResultEvent,
)
from app.cli.widgets import (
    CommandPalette, ConversationLog, InputBar, EMBER, MUTED, PANEL, PAPER, PETROL,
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
    ]

    def __init__(self, approval_id: str, tool_name: str,
                 arguments: dict, risk_hint: str, on_decision) -> None:
        super().__init__()
        self._approval_id = approval_id
        self._tool_name = tool_name
        self._arguments = arguments
        self._risk_hint = risk_hint
        self._on_decision = on_decision

    def compose(self) -> ComposeResult:
        args = json.dumps(self._arguments, ensure_ascii=False, indent=2)
        if len(args) > 800:
            args = args[:800] + "\n…"
        children = [
            Static(Text("Approval required", style=f"{EMBER} bold")),
            Static(Text(f"🔧 {self._tool_name}", style=f"{PETROL} bold")),
            Static(Text(args, style=MUTED)),
        ]
        if self._risk_hint:
            children.append(Static(Text(f"⚠ {self._risk_hint}", style=EMBER)))
        children.append(Horizontal(
            Button("Approve (y)", id="approve", variant="success"),
            Button("Reject (n)", id="reject", variant="error"),
            id="approval-actions",
        ))
        yield Container(*children, id="approval-modal")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self._decide(event.button.id == "approve")

    def action_approve(self) -> None:
        self._decide(True)

    def action_reject(self) -> None:
        self._decide(False)

    def _decide(self, approved: bool) -> None:
        self._on_decision(self._approval_id, approved, self._tool_name)
        self.dismiss(None)


# ── The app ─────────────────────────────────────────────────────────────────


CSS = f"""
Screen {{
    background: #0a0e14;
    color: {PAPER};
}}
#header {{
    background: {PANEL}; height: 1; dock: top;
    padding: 0 1; color: {PETROL};
}}
#header .meta {{ color: {MUTED}; }}
#conversation {{ padding: 0 1; }}
#bottom-stack {{
    dock: bottom; background: {PANEL}; border-top: solid #1f2630;
}}
#palette {{
    background: #0d1219; border-bottom: solid #1f2630;
    padding: 0 1; height: auto; max-height: 8; display: none;
}}
#bottom-row {{ height: 3; }}
#status {{
    width: 22; padding: 1 1; color: {MUTED};
    border-right: solid #1f2630;
}}
#prompt-glyph {{ width: 2; color: {PETROL}; padding: 1 0 0 0; }}
#msg-input {{ border: none; background: {PANEL}; }}
#msg-input:focus {{ border: none; }}
#approval-modal {{
    align: center middle; width: 70; height: auto; max-height: 80%;
    background: {PANEL}; border: solid {EMBER}; padding: 1 2;
}}
#approval-actions {{ height: 3; align-horizontal: center; padding: 1 0; }}
#approval-actions Button {{ margin: 0 1; }}
"""


class SjtuclawApp(App):
    """A single-column chat CLI over the Runtime."""

    CSS = CSS
    TITLE = "SJTUClaw"

    BINDINGS = [
        Binding("ctrl+n", "new_session", "New session"),
        Binding("ctrl+l", "clear_conversation", "Clear"),
        Binding("f1", "help", "Help"),
        Binding("ctrl+c", "quit", "Quit"),
        Binding("up", "palette_up", show=False, priority=True),
        Binding("down", "palette_down", show=False, priority=True),
        Binding("tab", "palette_accept", show=False, priority=True),
    ]

    def __init__(self, session_id: str, workspace: str, runtime_bundle) -> None:
        super().__init__()
        self.session_id = session_id
        self.workspace = workspace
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

    # ── layout ──────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        # Header (top) · Conversation (fills) · [palette + status|input] (bottom)
        yield Static(self._header_text(), id="header")
        yield ConversationLog(id="conversation")
        yield Vertical(
            CommandPalette(id="palette"),
            Horizontal(
                Static("idle", id="status"),
                InputBar(id="input-bar"),
                id="bottom-row",
            ),
            id="bottom-stack",
        )

    def on_mount(self) -> None:
        self._refresh_header()
        self._refresh_status()
        self.query_one("#msg-input", Input).focus()
        self.conversation.add_system(
            f"SJTUClaw CLI ready. workspace={self.workspace}  model={self.model_name}\n"
            f"Permission mode: {self.approval_manager.permission_mode}.  "
            f"Type / for commands. F1 for help."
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

    def _header_text(self) -> str:
        return (f"🦞 SJTUClaw   Provider: {self.model_name}   "
                f"Session: {self._session_title()}")

    def _refresh_header(self) -> None:
        try:
            self.query_one("#header", Static).update(self._header_text())
        except Exception:
            pass

    def _refresh_status(self) -> None:
        try:
            self.query_one("#status", Static).update(self._status)
        except Exception:
            pass

    # ── chat streaming ──────────────────────────────────────────────────

    def send_chat(self, text: str, skill_name: str | None = None) -> None:
        if self._chat_running or not text.strip():
            return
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
            self._resolve_approval,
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
            ws = getattr(intent, "workspace", None) or os.getcwd()
            name = getattr(intent, "name", None) or "CLI"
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
            result = self.intent_executor.fulfill(intent)
            if result.kind == "error":
                self.conversation.add_error(result.message)
                return
            r = result.result or {}
            for ln in r.get("lines", []) or []:
                self.conversation.add_system(str(ln))
            if k == "switch_session" and r.get("session_id"):
                self.session_id = r["session_id"]
                self._reload_conversation()
            self._refresh_header()
            return

        self.conversation.add_error(f"unhandled command intent: {k}")

    def _create_session(self, ws: str, name: str) -> None:
        session = self.session_manager.new(workspace_path=ws, title=name)
        if self.workspace_manager:
            self.workspace_manager.ensureBound(session.session_id, ws)
        self.session_id = session.session_id
        self.workspace = ws
        self.conversation.clear_all()
        self.conversation.add_system(f"new session {self.session_id[:8]} @ {ws}")
        self._refresh_header()

    def _reload_conversation(self) -> None:
        self.conversation.clear_all()
        session = self.session_manager.loadOrGet(self.session_id)
        if session is None:
            return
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
        self.conversation.add_system(f"switched to session {self.session_id[:8]}")
        self._refresh_header()

    # ── app-wide actions ────────────────────────────────────────────────

    def action_new_session(self) -> None:
        if self._chat_running:
            self.conversation.add_system("finish or abort the current run first.")
            return
        self._create_session(os.getcwd(), "CLI")

    def action_clear_conversation(self) -> None:
        self.conversation.clear_all()

    def action_help(self) -> None:
        self.conversation.add_system("── commands ──")
        for ci in self.command_registry.listCommands():
            if ci.hidden:
                continue
            params = " ".join((p.flag or p.name) for p in ci.params)
            self.conversation.add_system(f"/{ci.name} {params}".strip())
        self.conversation.add_system(
            "── keys ──  Ctrl+N new · Ctrl+L clear · F1 help · Ctrl+C quit · "
            "/ commands · Tab complete"
        )
