"""The ``/exit`` command (README §1.5).

Exit is process control and only meaningful for a CLI/TUI. There is no CLI on
master, and a web tab cannot/should not exit the server, so on the web UI
``/exit`` is a no-op: it returns an informational result the frontend displays.
(Runtime still owns the command so it parses/completes uniformly; the web simply
takes no exit action.)
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome
from app.runtime.commands.SlashCommand import SlashCommand


def buildExitCommand() -> list[SlashCommand]:
    def _exit(parsed) -> CommandOutcome:
        return CommandOutcome(kind="result", result={"title": "Exit", "lines": [
            "Exit is a CLI command and has no effect in the web UI.",
            "To leave, just close this browser tab/window.",
        ]})

    return [SlashCommand("exit", "Exit the program (CLI only; ignored in the web UI).", [], _exit)]
