"""The ``/session`` command family (README §2.5 + 汇总#3).

All five mandated commands are registered here. Each ``resolve`` only parses
the invocation into a ``CommandIntent`` - it performs no action and touches no
UI. The frontend fulfills each Intent via the existing ``/sessions`` REST
endpoints (no duplicate session-creation logic):

  /session new [--workspace P] [--name T]   -> CreateSessionIntent
  /session list                             -> ListSessionsIntent
  /session switch <name>                    -> SwitchSessionIntent (by name)
  /session switch --id <sessionId>          -> SwitchSessionIntent (by id)
  /session rename <new-name>                -> RenameSessionIntent (current)
  /session delete <name>                    -> DeleteSessionIntent (by name)
  /session delete --id <sessionId>          -> DeleteSessionIntent (by id)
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
    return CommandOutcome(
        kind="intent",
        intent=ListSessionsIntent(current_session_id=parsed.session_id),
    )


def _resolveSwitch(parsed) -> CommandOutcome:
    session_id = (parsed.args.get("id") or "").strip()
    if session_id:
        if parsed.positional:
            return CommandOutcome(
                kind="error",
                message="Use either a session name or --id, not both.",
            )
        return CommandOutcome(
            kind="intent",
            intent=SwitchSessionIntent(session_id, by_id=True),
        )
    if len(parsed.positional) != 1:
        return CommandOutcome(
            kind="error",
            message="Usage: /session switch <session-name> | /session switch --id <session-id>",
        )
    return CommandOutcome(
        kind="intent",
        intent=SwitchSessionIntent(parsed.positional[0], by_id=False),
    )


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
    session_id = (parsed.args.get("id") or "").strip()
    if session_id:
        if parsed.positional:
            return CommandOutcome(
                kind="error",
                message="Use either a session name or --id, not both.",
            )
        return CommandOutcome(
            kind="intent",
            intent=DeleteSessionIntent(session_id, by_id=True),
        )
    if len(parsed.positional) != 1:
        return CommandOutcome(
            kind="error",
            message="Usage: /session delete <session-name> | /session delete --id <session-id>",
        )
    return CommandOutcome(
        kind="intent",
        intent=DeleteSessionIntent(parsed.positional[0], by_id=False),
    )


def buildSessionCommands(
    path_completer: PathCompleter,
    session_completer=None,
) -> list[SlashCommand]:
    """Build the five /session commands.

    ``path_completer`` backs ``--workspace``; ``session_completer`` backs the
    name form of ``/session switch`` and ``/session delete``.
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
            description="Switch by session name; use --id for an exact id.",
            params=[
                CommandParam(
                    name="name", flag="", type="string",
                    description="Session name.",
                    completer=session_completer,
                ),
                CommandParam(
                    name="id", flag="--id", type="string",
                    description="Exact session id.",
                ),
            ],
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
            description="Delete by session name; use --id for an exact id.",
            params=[
                CommandParam(
                    name="name", flag="", type="string",
                    description="Session name.",
                    completer=session_completer,
                ),
                CommandParam(
                    name="id", flag="--id", type="string",
                    description="Exact session id.",
                ),
            ],
            resolve=_resolveDelete,
        ),
    ]
