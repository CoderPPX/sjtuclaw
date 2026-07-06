"""Application header showing runtime info."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.reactive import reactive
from textual.widgets import Static

from app.cli.runtime import getSessionManager, getModelName


class CliHeader(Static):
    """Header bar: SJTUClaw | Provider:Model | Session."""

    def compose(self) -> ComposeResult:
        self._model = getModelName()
        self._update_content()
        yield Static(id="header-text")

    def _update_content(self) -> None:
        sm = getSessionManager()
        cur = sm.current()
        session_name = cur.title if cur else "none"
        self.query_one("#header-text", Static).update(
            f"SJTUClaw    {self._model}    Session: {session_name}"
        )

    def on_mount(self) -> None:
        self.set_interval(1.0, self._update_content)
