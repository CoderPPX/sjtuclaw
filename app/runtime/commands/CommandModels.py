"""Data models for the unified Slash Command framework.

These are pure data carriers (no UI, no filesystem, no agent loop). The
CommandRegistry parses user input into ``ParsedCommand`` and each command's
``resolve`` turns that into a ``CommandOutcome`` - usually carrying a
``CommandIntent`` that a frontend fulfills via existing REST endpoints.

README §2.5 + 汇总#3: ``/session`` and other internal commands are handled by
the runtime and never sent to the LLM. Runtime only parses + emits Intents;
frontends decide how to complete the interaction (dialog, direct REST, CLI
prompt). See doc/api-reference-commands.md.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol


# ── Completion ───────────────────────────────────────────────────────────────

class Completer(Protocol):
    """Abstract value-completion for a command parameter (e.g. a path)."""

    def complete(self, partial: str) -> list["Completion"]:
        ...


class Completion:
    """A single autocomplete suggestion.

    ``insert`` is the text that replaces the partial token being completed;
    ``label`` is what the popup shows; ``detail`` is optional extra context.
    """

    def __init__(self, label: str, insert: str, detail: str = "") -> None:
        self.label = label
        self.insert = insert
        self.detail = detail

    def toDict(self) -> dict[str, Any]:
        return {"label": self.label, "insert": self.insert, "detail": self.detail}


class CompletionResult:
    """Result of completing an input string.

    ``kind`` is "commands" (completing a command name), "values" (completing a
    parameter value via a Completer) or "none". ``replace_from`` is the index in
    the original input from which the chosen ``insert`` should replace.
    """

    def __init__(
        self,
        kind: str = "none",
        items: list[Completion] | None = None,
        replace_from: int = 0,
    ) -> None:
        self.kind = kind
        self.items = items or []
        self.replace_from = replace_from

    def toDict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "items": [c.toDict() for c in self.items],
            "replace_from": self.replace_from,
        }


# ── Command definition ───────────────────────────────────────────────────────

class CommandParam:
    """One parameter of a SlashCommand.

    ``flag`` is the long form (e.g. ``--workspace``); positional parameters have
    ``flag == ""`` and are matched by order. ``completer`` provides value
    completion (e.g. PathCompleter for workspace). ``required`` is a soft hint
    used for documentation/completion only - hard validation belongs at the
    Intent-execution layer (e.g. ``POST /sessions`` rejects a missing workspace).
    """

    def __init__(
        self,
        name: str,
        flag: str = "",
        type: str = "string",
        required: bool = False,
        description: str = "",
        completer: Completer | None = None,
    ) -> None:
        self.name = name
        self.flag = flag
        self.type = type
        self.required = required
        self.description = description
        self.completer = completer


class CommandInfo:
    """Serializable description of a registered command, for the ``/`` popup."""

    def __init__(
        self,
        name: str,
        description: str = "",
        params: list[CommandParam] | None = None,
        aliases: list[str] | None = None,
        hidden: bool = False,
    ) -> None:
        self.name = name
        self.description = description
        self.params = params or []
        self.aliases = aliases or []
        self.hidden = hidden

    def toDict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "hidden": self.hidden,
            "params": [
                {
                    "name": p.name,
                    "flag": p.flag,
                    "type": p.type,
                    "required": p.required,
                    "description": p.description,
                }
                for p in self.params
            ],
            "aliases": self.aliases,
        }


class ParsedCommand:
    """A successfully parsed command invocation.

    ``command`` is the matched SlashCommand; ``args`` maps flag name -> value;
    ``positional`` is the ordered positional arguments; ``raw`` is the original
    input (without the leading ``/``).
    """

    def __init__(
        self,
        command: Any,
        args: dict[str, str] | None = None,
        positional: list[str] | None = None,
        raw: str = "",
        session_id: str | None = None,
        context_type: str = "session",
    ) -> None:
        self.command = command
        self.args = args or {}
        self.positional = positional or []
        self.raw = raw
        # Session-scoped commands (/compact, /skill usage, /skill <task>) read
        # this; set by CommandRegistry.dispatch from the caller's current session.
        self.session_id: str | None = session_id
        # "session" or "chat" - the owner type of session_id. Owner-scoped
        # commands (/task) use this to scope their operations correctly.
        self.context_type: str = context_type


# ── Intents ──────────────────────────────────────────────────────────────────

class CommandIntent:
    """Base for a unified command execution request.

    A frontend receives an Intent and decides how to fulfill it (e.g. open a
    dialog, call REST). Runtime never touches UI. Each subclass sets ``kind``.
    """

    kind: str = "intent"

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind}


class CreateSessionIntent(CommandIntent):
    """``/session new [--workspace P] [--name T]``.

    ``workspace`` is None when not provided -> frontend opens the existing
    WorkspaceDialog (pre-filling ``name`` if given). When ``workspace`` is
    present the frontend creates directly via ``POST /sessions``.
    """

    kind = "create_session"

    def __init__(self, workspace: str | None = None, name: str | None = None) -> None:
        self.workspace = workspace
        self.name = name

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind, "workspace": self.workspace, "name": self.name}


class ListSessionsIntent(CommandIntent):
    """``/session list`` with the caller's selected session, if any."""

    kind = "list_sessions"

    def __init__(self, current_session_id: str | None = None) -> None:
        self.current_session_id = current_session_id

    def toDict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "current_session_id": self.current_session_id,
        }


class SwitchSessionIntent(CommandIntent):
    """Resolve a session by name, or by id only when ``by_id`` is true."""

    kind = "switch_session"

    def __init__(self, selector: str, by_id: bool = False) -> None:
        self.selector = selector
        self.by_id = by_id

    def toDict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "selector": self.selector,
            "by_id": self.by_id,
        }


class RenameSessionIntent(CommandIntent):
    """``/session rename <sessionId> <title>`` -> frontend PATCHes the title."""

    kind = "rename_session"

    def __init__(self, session_id: str, title: str) -> None:
        self.session_id = session_id
        self.title = title

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind, "session_id": self.session_id, "title": self.title}


class DeleteSessionIntent(CommandIntent):
    """Resolve and delete a session by name, or by id with ``--id``."""

    kind = "delete_session"

    def __init__(self, selector: str, by_id: bool = False) -> None:
        self.selector = selector
        self.by_id = by_id

    def toDict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "selector": self.selector,
            "by_id": self.by_id,
        }


class SetPermissionModeIntent(CommandIntent):
    """``/approval <mode>`` -> switch the permission mode server-side.
    Mode is one of: ask, accept_edits, plan, full."""

    kind = "set_permission_mode"

    def __init__(self, mode: str) -> None:
        self.mode = mode

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind, "mode": self.mode}


class ExitIntent(CommandIntent):
    """``/exit`` -> the frontend exits. CLI quits the app; web shows a
    'close the tab' message (a web tab cannot/should not exit the server)."""

    kind = "exit"

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind}


class SkillRunIntent(CommandIntent):
    """``/skill <skill-name> <task>`` -> frontend runs the task with the skill
    loaded, via the existing ``/chat/stream`` flow with the ``skill`` field set."""

    kind = "skill_run"

    def __init__(self, skill_name: str, task: str) -> None:
        self.skill_name = skill_name
        self.task = task

    def toDict(self) -> dict[str, Any]:
        return {"kind": self.kind, "skill_name": self.skill_name, "task": self.task}


# ── Outcome ──────────────────────────────────────────────────────────────────

class CommandOutcome:
    """The result of dispatching a command.

    kind == "intent" -> ``intent`` is a CommandIntent for a frontend to fulfill.
    kind == "result" -> ``result`` is a directly-usable payload (future
                        result-returning commands like ``/memory list``).
    kind == "error"  -> ``message`` explains the parse/dispatch failure.
    """

    def __init__(
        self,
        kind: str = "error",
        intent: CommandIntent | None = None,
        result: Any = None,
        message: str = "",
    ) -> None:
        self.kind = kind
        self.intent = intent
        self.result = result
        self.message = message

    def toDict(self) -> dict[str, Any]:
        if self.kind == "intent":
            return {"kind": "intent", "intent": self.intent.toDict() if self.intent else None}
        if self.kind == "result":
            return {"kind": "result", "result": self.result}
        return {"kind": "error", "message": self.message}


# Type alias for a command's resolve function. Returning CommandOutcome (rather
# than just CommandIntent) keeps the contract uniform for future result-returning
# / side-effecting commands without a later widening.
ResolveFn = Callable[[ParsedCommand], CommandOutcome]
