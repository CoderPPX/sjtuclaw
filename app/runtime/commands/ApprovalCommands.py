"""The ``/approval`` command (Phase 2/3 permission mode switch).

  /approval <mode>   -> SetPermissionIntent

The mode is one of: ask, accept_edits, plan, full. The command is hidden in
the WebGUI popup (hidden=True) because the topbar dropdown provides the same
function. It still dispatches through the Gateway API so the UI dropdown can
use the same backend path.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText
from app.runtime.commands.CommandModels import CommandOutcome, CommandParam, SetPermissionModeIntent
from app.runtime.commands.SlashCommand import SlashCommand


MODE_HELP = "Permission mode: ask (prompt all), accept_edits (auto-approve writes), plan (read-only), or full (auto-approve all)."


def buildApprovalCommands() -> list[SlashCommand]:
    def _resolve(parsed) -> CommandOutcome:
        mode = parsed.positional[0] if parsed.positional else ""
        if not mode:
            return CommandOutcome(kind="error",
                                  message=LocalizedText("command.usage",f"Usage: /approval <mode>. {MODE_HELP}",syntax="/approval <ask|accept_edits|plan|full>"))
        return CommandOutcome(
            kind="intent",
            intent=SetPermissionModeIntent(mode=mode),
        )

    return [SlashCommand(
        name="approval",
        description=LocalizedText("command.description.approval",f"Switch permission mode. {MODE_HELP}"),
        params=[
            CommandParam(name="mode", flag="", type="string", description=LocalizedText("command.param.permission",MODE_HELP)),
        ],
        resolve=_resolve,
        hidden=True,  # WebGUI has a topbar dropdown; hidden from the popup
    )]
