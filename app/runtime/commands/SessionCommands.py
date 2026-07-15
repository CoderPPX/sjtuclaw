"""The ``/session`` command family (README §2.5 + 汇总#3).

All five mandated commands are registered here. Each ``resolve`` only parses
the invocation into a ``CommandIntent`` - it performs no action and touches no
UI. The frontend fulfills each Intent via the existing ``/sessions`` REST
endpoints (no duplicate session-creation logic):

  /session new [--workspace P] [--name T]   -> CreateSessionIntent
  /session list                             -> ListSessionsIntent
  /session switch <name>                    -> SwitchSessionIntent (name or id)
  /session rename <new-name>                -> RenameSessionIntent (current)
  /session delete <sessionId>               -> DeleteSessionIntent
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import (
    CommandOutcome, CommandParam, CreateSessionIntent, DeleteSessionIntent,
    ListSessionsIntent, RenameSessionIntent, SwitchSessionIntent,
)
from app.runtime.commands.Completer import PathCompleter
from app.runtime.commands.SlashCommand import SlashCommand


def _resolveNew(parsed) -> CommandOutcome:
    ws = parsed.args.get("workspace")
    if ws is not None:
        ws = ws.strip() or None
    name = parsed.args.get("name")
    if name is not None:
        name = name.strip() or None
    return CommandOutcome(kind="intent", intent=CreateSessionIntent(workspace=ws, name=name))


def _resolveList(parsed) -> CommandOutcome:
    return CommandOutcome(kind="intent", intent=ListSessionsIntent())


def _resolveSwitch(parsed) -> CommandOutcome:
    if not parsed.positional:
        return CommandOutcome(kind="error", message="Usage: /session switch <session-name>")
    # The selector is resolved (name -> id) server-side by IntentExecutor.
    return CommandOutcome(kind="intent", intent=SwitchSessionIntent(parsed.positional[0]))


def _resolveRename(parsed) -> CommandOutcome:
    if not parsed.positional:
        return CommandOutcome(kind="error", message="Usage: /session rename <new-name>")
    # parsed.session_id is the caller's current session (set by dispatch) -
    # /session rename renames the CURRENT session, not an arbitrary id.
    return CommandOutcome(
        kind="intent",
        intent=RenameSessionIntent(parsed.session_id, parsed.positional[0]),
    )


def _resolveDelete(parsed) -> CommandOutcome:
    if not parsed.positional:
        return CommandOutcome(kind="error", message="Usage: /session delete <sessionId>")
    return CommandOutcome(kind="intent", intent=DeleteSessionIntent(parsed.positional[0]))


def buildSessionCommands(
    path_completer: PathCompleter,
    session_completer=None,
) -> list[SlashCommand]:
    """Build the five /session commands.

    ``path_completer`` backs ``--workspace``; ``session_completer`` backs
    ``/session switch <name>`` (lists session titles).
    """
    return [
        SlashCommand(
            name="session new",
            description="Create a new session. Without --workspace, opens the workspace dialog.",
            params=[
                CommandParam(
                    name="workspace", flag="--workspace", type="path",
                    description="Workspace directory (absolute or ~).",
                    completer=path_completer,
                ),
                CommandParam(
                    name="name", flag="--name", type="string",
                    description="Session title.",
                ),
            ],
            resolve=_resolveNew,
        ),
        SlashCommand(
            name="session list",
            description="List all sessions.",
            params=[],
            resolve=_resolveList,
        ),
        SlashCommand(
            name="session switch",
            description="Switch to a session by its name (or id).",
            params=[CommandParam(
                name="name", flag="", type="string",
                description="Session name (or id) to switch to.",
                completer=session_completer,
            )],
            resolve=_resolveSwitch,
        ),
        SlashCommand(
            name="session rename",
            description="Rename the current session.",
            params=[
                CommandParam(name="new_name", flag="", type="string", description="New session title (quote if it has spaces)."),
            ],
            resolve=_resolveRename,
        ),
        SlashCommand(
            name="session delete",
            description="Delete a session by its id.",
            params=[CommandParam(name="sessionId", flag="", type="string", description="Session id.")],
            resolve=_resolveDelete,
        ),
    ]
