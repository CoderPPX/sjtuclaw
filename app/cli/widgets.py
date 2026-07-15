"""Textual widgets for the SJTUClaw CLI.

Presentation only - all data comes from the Runtime. The conversation is a
VerticalScroll of Static widgets (one per message/tool/result); the assistant
bubble accumulates streaming deltas live; the command palette is a filtered
completion list driven by the Runtime CommandRegistry.
"""

from __future__ import annotations

import json
from typing import Any

from rich.panel import Panel
from rich.text import Text
from textual.containers import Container, Horizontal, VerticalScroll, Vertical
from textual.widgets import Input, Static


# Design tokens (cohesive with the WebGUI identity).
INK = "#0a0e14"
PANEL = "#11161f"
PETROL = "#00e5cc"
EMBER = "#ff5d4d"
MUTED = "#5a6b7a"
PAPER = "#d8e2ec"
DIM = "#8a9aab"


class AssistantBubble(Static):
    """A streaming assistant message. Accumulates deltas and re-renders."""

    def __init__(self) -> None:
        super().__init__("")
        self._buf: list[str] = []

    def append(self, delta: str) -> None:
        self._buf.append(delta)
        self.update(Text("".join(self._buf), style=PAPER))


class ConversationLog(VerticalScroll):
    """The chat transcript. Each message is its own widget (never cached)."""

    def _scroll(self) -> None:
        try:
            self.scroll_end(animate=False)
        except Exception:
            pass

    def add_user(self, text: str) -> None:
        self.mount(Static(Text(f"▸ {text}", style=f"{PETROL} bold")))
        self._scroll()

    def begin_assistant(self) -> AssistantBubble:
        bubble = AssistantBubble()
        self.mount(bubble)
        self._scroll()
        return bubble

    def add_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> None:
        body = json.dumps(arguments, ensure_ascii=False, indent=2)
        self.mount(Static(Panel(
            Text(body, style=DIM),
            title=f"🔧 {tool_name}", title_align="left",
            border_style=PETROL, padding=(0, 1),
        )))
        self._scroll()

    def add_tool_result(self, tool_name: str, result: str, is_error: bool) -> None:
        color = EMBER if is_error else MUTED
        self.mount(Static(Panel(
            Text(str(result), style=color),
            title=f"📄 {tool_name} result", title_align="left",
            border_style=color, padding=(0, 1),
        )))
        self._scroll()

    def add_system(self, text: str) -> None:
        self.mount(Static(Text(text, style=f"{MUTED} italic")))
        self._scroll()

    def add_error(self, text: str) -> None:
        self.mount(Static(Text(f"✗ {text}", style=EMBER)))
        self._scroll()

    def clear_all(self) -> None:
        for child in list(self.children):
            child.remove()


class InputBar(Horizontal):
    """The prompt + input row at the bottom."""

    def compose(self):
        yield Static(Text("› ", style=PETROL), id="prompt-glyph")
        yield Input(placeholder="Message…  type / for commands  (Enter send · Tab complete)",
                    id="msg-input")

    @property
    def value(self) -> str:
        return self.query_one("#msg-input", Input).value

    @property
    def cursor(self) -> int:
        return self.query_one("#msg-input", Input).cursor_position

    def set_value(self, v: str) -> None:
        inp = self.query_one("#msg-input", Input)
        inp.value = v
        inp.cursor_position = len(v)

    def clear(self) -> None:
        inp = self.query_one("#msg-input", Input)
        inp.value = ""

    def focus_input(self) -> None:
        self.query_one("#msg-input", Input).focus()


class CommandPalette(Static):
    """A filtered completion list. Hidden when idle, shown while typing ``/``.
    The App drives up/down/tab via priority bindings while the Input keeps focus."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__("", *args, **kwargs)
        self._items: list[dict[str, Any]] = []
        self._replace_from: int = 0
        self._selected: int = 0
        # Height 0 (not display:none) when idle: the widget stays in the dock
        # layout so growing it re-positions the input row below it. display:none
        # would remove it from the layout and cause overlap when re-shown.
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
        """Return the text with the selected completion applied, or None."""
        if not self._items:
            return None
        item = self._items[self._selected]
        return current_text[: self._replace_from] + item.get("insert", "")

    def _refresh(self) -> None:
        if not self._items:
            self.styles.height = 0
            return
        self.styles.height = "auto"
        lines: list[str] = []
        for i, it in enumerate(self._items):
            mark = "▸" if i == self._selected else " "
            label = str(it.get("label", ""))
            detail = str(it.get("detail", ""))
            if i == self._selected:
                line = f"[{PETROL} bold]{mark} {label}[/]"
            else:
                line = f"[{PAPER}]{mark} {label}[/]"
            if detail:
                line += f"  [{MUTED}]{detail}[/]"
            lines.append(line)
        self.update("\n".join(lines))



class BottomArea(Vertical):
    """Bottom stack docked as one unit: completion palette (top, height 0 when
    idle) above the status|input row. ``height: auto`` is required so the
    Vertical sizes to its children and docks (without it, a layout container
    fills the screen and ignores dock)."""

    DEFAULT_CSS = """
    BottomArea { dock: bottom; height: auto; }
    """

    def compose(self):
        yield CommandPalette(id="palette")
        yield Horizontal(
            Static("idle", id="status"),
            InputBar(id="input-bar"),
            id="bottom-row",
        )
