"""The ``/exit`` command (README §1.5).

Exit is process control. The command emits an ``ExitIntent``; each frontend
fulfills it appropriately: the CLI quits the app, the web UI shows a 'close
the tab' message (a web tab cannot/should not exit the server process).
Runtime still owns the command so it parses/completes uniformly.
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome, ExitIntent
from app.runtime.commands.SlashCommand import SlashCommand


def buildExitCommand() -> list[SlashCommand]:
    def _exit(parsed) -> CommandOutcome:
        return CommandOutcome(kind="intent", intent=ExitIntent())

    return [SlashCommand("exit", "Exit the program (CLI quits; web shows a close message).", [], _exit)]
