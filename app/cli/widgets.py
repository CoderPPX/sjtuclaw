"""High-fidelity Textual widgets for the SJTUClaw CLI.

This module is presentation-only. Runtime state and command behavior stay in
``app.cli.app``; the widgets provide a restrained, terminal-native visual
system inspired by the WebGUI identity.
"""

from __future__ import annotations

import json
from typing import Any

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Collapsible, Input, Static


# OLED console palette. The line colors are deliberately chromatic rather than
# generic gray so hierarchy survives terminals with reduced color precision.
INK = "#06090e"
PANEL = "#0d131c"
PANEL_RAISED = "#121b27"
SHELL = "#1d2b3a"
PETROL = "#35e6c3"
CYAN = "#7dd8ee"
EMBER = "#ff7867"
GOLD = "#e5c36a"
MUTED = "#66788d"
PAPER = "#e7eef5"
DIM = "#9babbc"


def _label(name: str, accent: str, detail: str = "") -> Text:
    label = Text()
    label.append("● ", style=accent)
    label.append(name.upper(), style=f"bold {accent}")
    if detail:
        label.append(f"  /  {detail.upper()}", style=MUTED)
    return label


class MessageBlock(Static):
    """A double-bezel transcript card: TCSS shell outside, Rich panel inside."""

    def __init__(
        self,
        role: str,
        body: str,
        *,
        accent: str,
        variant: str,
        detail: str = "",
        body_style: str = PAPER,
    ) -> None:
        super().__init__("", classes=f"message-shell {variant}")
        self._role = role
        self._body = body
        self._accent = accent
        self._detail = detail
        self._body_style = body_style
        self.update(self._render_card())

    def _render_card(self) -> Panel:
        return Panel(
            Text(self._body, style=self._body_style),
            title=_label(self._role, self._accent, self._detail),
            title_align="left",
            border_style=self._accent,
            box=box.ROUNDED,
            padding=(0, 1),
        )


class AssistantBubble(MessageBlock):
    """A streaming assistant card that accumulates deltas in place."""

    def __init__(self) -> None:
        self._buf: list[str] = []
        super().__init__(
            "claw",
            "",
            accent=CYAN,
            variant="assistant-message",
            detail="response",
        )

    def append(self, delta: str) -> None:
        self._buf.append(delta)
        self._body = "".join(self._buf)
        self.update(self._render_card())


class ToolChainBlock(Collapsible):
    """A compact, expandable ledger for a contiguous run of tool activity."""

    def __init__(self, *, collapsed: bool = True) -> None:
        self._events: list[dict[str, Any]] = []
        self._body = Static("", classes="tool-chain-body")
        super().__init__(
            self._body,
            title="Called 0 tools",
            collapsed=collapsed,
            classes="tool-chain-message",
        )

    def append_call(self, tool_name: str, arguments: dict[str, Any]) -> None:
        self._events.append({
            "kind": "call",
            "tool_name": tool_name,
            "arguments": arguments,
        })
        self._refresh()

    def append_result(self, tool_name: str, result: str, is_error: bool) -> None:
        self._events.append({
            "kind": "result",
            "tool_name": tool_name,
            "result": str(result),
            "is_error": is_error,
        })
        self._refresh()

    def _refresh(self) -> None:
        self.title = self._make_title()
        self._body.update(self._render_body())

    def _make_title(self) -> str:
        calls = [e for e in self._events if e["kind"] == "call"]
        tool_count = len(calls)
        if tool_count == 0:
            tool_count = len([e for e in self._events if e["kind"] == "result"])
        return f"Called {tool_count} {'tool' if tool_count == 1 else 'tools'}"

    def _render_body(self) -> Group:
        rows = []
        for idx, event in enumerate(self._events, 1):
            tool_name = event.get("tool_name", "tool")
            if event["kind"] == "call":
                payload = json.dumps(event.get("arguments", {}), ensure_ascii=False, indent=2)
                title = _label(f"{idx:02d} call", GOLD, tool_name)
                style = DIM
                border = GOLD
            else:
                payload = str(event.get("result", ""))
                failed = bool(event.get("is_error"))
                title = _label(f"{idx:02d} {'failed' if failed else 'result'}", EMBER if failed else MUTED, tool_name)
                style = EMBER if failed else DIM
                border = EMBER if failed else SHELL
            rows.append(Panel(
                Text(payload, style=style),
                title=title,
                title_align="left",
                border_style=border,
                box=box.ROUNDED,
                padding=(0, 1),
            ))
        return Group(*rows) if rows else Group(Text("No tool events yet.", style=MUTED))


class ConversationLog(VerticalScroll):
    """Scrollable, asymmetric transcript with one widget per event."""

    def __init__(self, *children, **kwargs) -> None:
        super().__init__(*children, **kwargs)
        self._active_tool_chain: ToolChainBlock | None = None
        self._tool_chains_expanded = False

    def _scroll(self) -> None:
        try:
            # Newly mounted message cards don't have a final height until the
            # next layout pass. The two-stage defer first lets the mount event
            # run, then waits for its layout refresh before measuring the end.
            self.call_later(self._scroll_after_mount)
        except Exception:
            pass

    def _scroll_after_mount(self) -> None:
        self.call_after_refresh(self.scroll_end, animate=False)

    def add_welcome(self, workspace: str, model: str, permission: str) -> None:
        self._seal_tool_chain()
        title = Text("SJTUCLAW  /  CONSOLE ONLINE", style=f"bold {PAPER}")
        title.append("\n")
        title.append("A focused interface for agent work.", style=DIM)

        facts = Text()
        facts.append("WORKSPACE  ", style=MUTED)
        facts.append(workspace, style=PAPER)
        facts.append("\nMODEL      ", style=MUTED)
        facts.append(model, style=CYAN)
        facts.append("\nPERMISSION ", style=MUTED)
        facts.append(permission, style=GOLD)

        hint = Text()
        hint.append("ENTER", style=f"bold {PETROL}")
        hint.append(" send   ", style=MUTED)
        hint.append("/", style=f"bold {PETROL}")
        hint.append(" commands   ", style=MUTED)
        hint.append("F1", style=f"bold {PETROL}")
        hint.append(" command index", style=MUTED)

        self.mount(Static(
            Panel(
                Group(title, Text(""), facts, Text(""), hint),
                border_style=SHELL,
                box=box.ROUNDED,
                padding=(1, 2),
            ),
            classes="welcome-shell",
        ))
        self._scroll()

    def add_user(self, text: str) -> None:
        self._seal_tool_chain()
        self.mount(MessageBlock(
            "you",
            text,
            accent=PETROL,
            variant="user-message",
            detail="request",
        ))
        self._scroll()

    def begin_assistant(self) -> AssistantBubble:
        self._seal_tool_chain()
        bubble = AssistantBubble()
        self.mount(bubble)
        self._scroll()
        return bubble

    def add_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> None:
        chain = self._ensure_tool_chain()
        chain.append_call(tool_name, arguments)
        self._scroll()

    def add_tool_result(self, tool_name: str, result: str, is_error: bool) -> None:
        chain = self._ensure_tool_chain()
        chain.append_result(tool_name, result, is_error)
        self._scroll()

    def add_system(self, text: str) -> None:
        self._seal_tool_chain()
        line = Text()
        line.append("◇  ", style=MUTED)
        line.append(text, style=f"italic {DIM}")
        self.mount(Static(line, classes="system-message"))
        self._scroll()

    def add_error(self, text: str) -> None:
        self._seal_tool_chain()
        self.mount(MessageBlock(
            "error",
            text,
            accent=EMBER,
            variant="error-message",
            detail="attention",
            body_style=EMBER,
        ))
        self._scroll()

    def clear_all(self) -> None:
        self._seal_tool_chain()
        for child in list(self.children):
            child.remove()

    def toggle_tool_chains(self) -> bool:
        self._tool_chains_expanded = not self._tool_chains_expanded
        for child in self.children:
            if isinstance(child, ToolChainBlock):
                child.collapsed = not self._tool_chains_expanded
        return self._tool_chains_expanded

    def _ensure_tool_chain(self) -> ToolChainBlock:
        if self._active_tool_chain is None:
            self._active_tool_chain = ToolChainBlock(
                collapsed=not self._tool_chains_expanded
            )
            self.mount(self._active_tool_chain)
        return self._active_tool_chain

    def _seal_tool_chain(self) -> None:
        self._active_tool_chain = None


class InputBar(Horizontal):
    """Machined prompt shell at the bottom of the console."""

    def compose(self):
        yield Static(Text("›_", style=f"bold {PETROL}"), id="prompt-glyph")
        yield Input(
            placeholder="Ask SJTUClaw anything…",
            id="msg-input",
        )
        yield Static(Text("ENTER ↵", style=MUTED), id="send-hint")

    @property
    def value(self) -> str:
        return self.query_one("#msg-input", Input).value

    @property
    def cursor(self) -> int:
        return self.query_one("#msg-input", Input).cursor_position

    def set_value(self, value: str) -> None:
        input_widget = self.query_one("#msg-input", Input)
        input_widget.value = value
        input_widget.cursor_position = len(value)

    def clear(self) -> None:
        self.query_one("#msg-input", Input).value = ""

    def focus_input(self) -> None:
        self.query_one("#msg-input", Input).focus()


class CommandPalette(Static):
    """Runtime-driven completion palette kept in the input's visual orbit."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__("", *args, **kwargs)
        self._items: list[dict[str, Any]] = []
        self._replace_from = 0
        self._selected = 0
        self.styles.height = 0

    def set_items(self, items: list[dict[str, Any]], replace_from: int) -> None:
        self._items = items
        self._replace_from = replace_from
        self._selected = 0
        self._refresh()

    def hide(self) -> None:
        self._items = []
        self.styles.height = 0
        self.update("")

    def visible(self) -> bool:
        return bool(self._items)

    def move(self, delta: int) -> None:
        if not self._items:
            return
        self._selected = (self._selected + delta) % len(self._items)
        self._refresh()

    def accept(self, current_text: str) -> str | None:
        if not self._items:
            return None
        item = self._items[self._selected]
        return current_text[: self._replace_from] + item.get("insert", "")

    def _refresh(self) -> None:
        if not self._items:
            self.styles.height = 0
            return

        self.styles.height = "auto"
        lines: list[Text] = [
            Text("COMMAND INDEX  /  ↑↓ SELECT  ·  TAB ACCEPT", style=f"bold {MUTED}")
        ]
        for index, item in enumerate(self._items):
            selected = index == self._selected
            line = Text()
            line.append("  └─ " if selected else "     ", style=PETROL if selected else MUTED)
            line.append(
                str(item.get("label", "")),
                style=f"bold {PETROL}" if selected else PAPER,
            )
            detail = str(item.get("detail", ""))
            if detail:
                line.append(f"  {detail}", style=MUTED)
            lines.append(line)
        self.update(Group(*lines))


class BottomArea(Vertical):
    """Detached command island containing status, palette, and input."""

    DEFAULT_CSS = """
    BottomArea {
        dock: bottom;
        height: auto;
    }
    """

    def compose(self):
        yield CommandPalette(id="palette")
        yield Horizontal(
            Static("● READY", id="status"),
            Static("CTRL+N NEW   CTRL+L CLEAR   F1 HELP", id="key-hints"),
            id="status-row",
        )
        yield InputBar(id="input-bar")
