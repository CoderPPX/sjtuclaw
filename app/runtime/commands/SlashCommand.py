"""A registered SlashCommand.

Each command has a full invocation path (``name``, without the leading ``/``,
e.g. ``"session new"``), a human description, a list of ``CommandParam``s, and
a ``resolve`` function that turns a parsed invocation into a ``CommandOutcome``
(usually carrying a ``CommandIntent`` for a frontend to fulfill).

Commands are registered in ``CommandRegistry``. Adding a new command (e.g.
``/workspace``, ``/agent``, ``/tool``) means defining a SlashCommand and
registering it - see ``SessionCommands`` for the pattern.
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandInfo, CommandParam, ParsedCommand, ResolveFn


class SlashCommand:
    def __init__(
        self,
        name: str,
        description: str,
        params: list[CommandParam] | None = None,
        resolve: ResolveFn | None = None,
        aliases: list[str] | None = None,
        hidden: bool = False,
    ) -> None:
        # name is the full path without leading "/", e.g. "session new".
        self._name = name
        self._description = description
        self._params = params or []
        self._resolve = resolve
        self._aliases = aliases or []
        self._hidden = hidden
        # Pre-split for parser matching: ["session", "new"].
        self._tokens = name.split()

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def params(self) -> list[CommandParam]:
        return self._params

    @property
    def aliases(self) -> list[str]:
        return self._aliases

    @property
    def hidden(self) -> bool:
        return self._hidden

    @hidden.setter
    def hidden(self, value: bool) -> None:
        self._hidden = value

    @property
    def tokens(self) -> list[str]:
        return self._tokens

    def info(self) -> CommandInfo:
        return CommandInfo(
            name=self._name,
            description=self._description,
            params=list(self._params),
            aliases=list(self._aliases),
            hidden=self._hidden,
        )

    def resolve(self, parsed: ParsedCommand):
        """Run this command's resolve fn. Returns a CommandOutcome."""
        if self._resolve is None:
            from app.runtime.commands.CommandModels import CommandOutcome
            return CommandOutcome(kind="error", message=f"Command '{self._name}' has no resolve implementation")
        return self._resolve(parsed)

    def paramByFlag(self, flag: str) -> CommandParam | None:
        for p in self._params:
            if p.flag == flag:
                return p
        return None
