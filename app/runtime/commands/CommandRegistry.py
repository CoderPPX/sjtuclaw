"""CommandRegistry - the Runtime-owned Slash Command engine.

Responsibilities (README §2.5 + 汇总#3: internal commands handled by runtime,
never sent to the LLM):
  - register commands
  - list / fuzzy-search commands
  - parse + dispatch a command string -> CommandOutcome (usually an Intent)
  - auto-complete a partial input -> CompletionResult

Runtime only parses + emits; frontends fulfill Intents. The registry has no UI
and no filesystem dependency (PathCompleter is injected by the bridge).
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText, errorText

from app.runtime.commands.CommandModels import (
    CommandInfo, CommandOutcome, Completion, CompletionResult,
)
from app.runtime.commands.CommandParser import (
    buildParsed, isPrefixOfCommand, matchCommand, tokenize,
)
from app.runtime.commands.FuzzyMatcher import fuzzyMatch
from app.runtime.commands.SlashCommand import SlashCommand


class CommandRegistry:
    def __init__(self) -> None:
        self._commands: list[SlashCommand] = []

    # ── registration ──────────────────────────────────────────────────────
    def register(self, cmd: SlashCommand) -> None:
        self._commands.append(cmd)

    def registerAll(self, cmds: list[SlashCommand]) -> None:
        for c in cmds:
            self.register(c)

    def listCommands(self) -> list[CommandInfo]:
        return [c.info() for c in self._commands]

    # ── search ────────────────────────────────────────────────────────────
    def search(self, q: str) -> list[CommandInfo]:
        q = q.strip()
        if not q:
            return self.listCommands()
        scored: list[tuple[SlashCommand, int]] = []
        for c in self._commands:
            texts = [c.name] + list(c.aliases) + [c.description]
            scores = [fuzzyMatch(q, t) for t in texts]
            good = [s for s in scores if s is not None]
            if good:
                scored.append((c, max(good)))
        scored.sort(key=lambda x: x[1], reverse=True)
        return [c.info() for c, _ in scored]

    # ── dispatch ──────────────────────────────────────────────────────────
    def dispatch(
        self,
        input: str,
        session_id: str | None = None,
        context_type: str = "session",
    ) -> CommandOutcome:
        text = input.strip()
        if not text.startswith("/"):
            return CommandOutcome(kind="error", message=LocalizedText('command.notCommand', "Not a command"))
        body = text[1:].strip()
        if not body:
            return CommandOutcome(kind="error", message=LocalizedText('command.empty', "Empty command"))
        token_texts = [t.text for t in tokenize(body)]
        cmd = matchCommand(token_texts, self._commands)
        if cmd is None:
            prefixes = isPrefixOfCommand(token_texts, self._commands)
            if prefixes:
                names = ", ".join("/" + c.name for c in prefixes)
                return CommandOutcome(
                    kind="error",
                    message=LocalizedText('command.incomplete', f"Incomplete command: /{' '.join(token_texts)}. Try: {names}", commands=names),
                )
            return CommandOutcome(
                kind="error",
                message=LocalizedText('command.unknownName', f"Unknown command: /{' '.join(token_texts)}", command='/'+' '.join(token_texts)),
            )
        try:
            parsed = buildParsed(cmd, token_texts)
        except ValueError as e:
            return CommandOutcome(kind="error", message=errorText(e,"command.failed"))
        parsed.session_id = session_id
        parsed.context_type = context_type
        return cmd.resolve(parsed)

    # ── completion ────────────────────────────────────────────────────────
    def complete(self, input: str, cursor: int | None = None,
                 skip_hidden: bool = False) -> CompletionResult:
        cursor = cursor if cursor is not None else len(input)
        if cursor > len(input):
            cursor = len(input)
        pre = input[:cursor]
        if not pre.startswith("/"):
            return CompletionResult(kind="none")
        body = pre[1:]
        offset = 1  # the leading "/"

        toks = tokenize(body)
        if body == "" or body[-1].isspace():
            new_token = True
            partial = ""
            complete_tokens = [t.text for t in toks]
            replace_from = cursor
        else:
            new_token = False
            last = toks[-1]
            complete_tokens = [t.text for t in toks[:-1]]
            partial = last.text
            replace_from = offset + last.start

        matched = matchCommand(complete_tokens, self._commands)

        # ── Branch 1: still completing a command name ─────────────────────
        if matched is None:
            return self._completeCommandName(complete_tokens, partial, replace_from, skip_hidden)

        # ── Branch 2: command matched - complete flags / values ───────────
        remaining = complete_tokens[len(matched.tokens):]

        # 2a: typing a flag (--name or --name=value)
        if partial.startswith("--"):
            # --flag=value form: complete the value via the flag's completer
            if "=" in partial:
                flag, _, val = partial.partition("=")
                param = matched.paramByFlag(flag)
                if param is not None and param.completer is not None:
                    items = param.completer.complete(val)
                    return CompletionResult(kind="values", items=items, replace_from=replace_from + len(flag) + 1)
                return CompletionResult(kind="none", replace_from=replace_from)
            used = set(t.split("=", 1)[0] for t in remaining if t.startswith("--"))
            items = [
                Completion(label=p.flag, insert=p.flag + " ", detail=p.description)
                for p in matched.params
                if p.flag and p.flag.startswith(partial) and p.flag not in used
            ]
            return CompletionResult(kind="commands", items=items, replace_from=replace_from)

        # 2b: completing the value of a flag that has a completer.
        # A token with '=' is already a complete --flag=value pair, not a flag
        # awaiting its value, so it falls through to 2c (suggest next flag).
        if remaining and remaining[-1].startswith("--") and "=" not in remaining[-1]:
            param = matched.paramByFlag(remaining[-1])
            if param is not None and param.completer is not None:
                items = param.completer.complete(partial)
                return CompletionResult(kind="values", items=items, replace_from=replace_from)
            # value-flag without a completer (e.g. free text) - nothing to offer
            return CompletionResult(kind="none", replace_from=replace_from)

        # 2c: a subcommand or flag may follow
        if new_token or partial == "" or (partial and not partial.startswith("--")):
            # Subcommands that extend this command, e.g. /skill -> list/show/usage.
            extenders = [
                c for c in self._commands
                if len(c.tokens) > len(matched.tokens)
                and c.tokens[: len(matched.tokens)] == matched.tokens
                and (not skip_hidden or not c.hidden)
            ]
            if extenders:
                items = []
                for c in extenders:
                    next_tokens = c.tokens[len(matched.tokens):]
                    if partial and fuzzyMatch(partial, next_tokens[0]) is None:
                        continue
                    items.append(Completion(label=c.name, insert=" ".join(next_tokens) + " ", detail=c.description))
                seen: set[str] = set()
                dedup: list[Completion] = []
                for it in items:
                    if it.insert not in seen:
                        seen.add(it.insert)
                        dedup.append(it)
                return CompletionResult(kind="commands", items=dedup, replace_from=replace_from)
            # Positional value with a completer, e.g. /file <path>
            if not partial.startswith("--"):
                positionals_typed = sum(1 for t in remaining if not t.startswith("--"))
                positional_params = [p for p in matched.params if not p.flag]
                if positionals_typed < len(positional_params):
                    p = positional_params[positionals_typed]
                    if p.completer is not None:
                        items = p.completer.complete(partial)
                        return CompletionResult(kind="values", items=items, replace_from=replace_from)
            # No subcommands: at a genuine new-token position, suggest unused flags.
            if new_token or partial == "":
                used = set(t.split("=", 1)[0] for t in remaining if t.startswith("--"))
                items = [
                    Completion(label=p.flag, insert=p.flag + " ", detail=p.description)
                    for p in matched.params
                    if p.flag and p.flag not in used
                ]
                return CompletionResult(kind="commands", items=items, replace_from=replace_from)

        # typing a positional with no completer
        return CompletionResult(kind="none", replace_from=replace_from)

    def _completeCommandName(
        self, complete_tokens: list[str], partial: str, replace_from: int,
        skip_hidden: bool = False,
    ) -> CompletionResult:
        # Commands that extend the typed prefix (or all, if none typed).
        if complete_tokens:
            candidates = [
                c for c in self._commands
                if c.tokens[: len(complete_tokens)] == complete_tokens
                and len(c.tokens) > len(complete_tokens)
                and (not skip_hidden or not c.hidden)
            ]
        else:
            candidates = [c for c in self._commands if not skip_hidden or not c.hidden]

        items: list[Completion] = []
        for c in candidates:
            next_tokens = c.tokens[len(complete_tokens):]
            if not next_tokens:
                continue
            # fuzzy/prefix match the next token against what's being typed
            if partial and fuzzyMatch(partial, next_tokens[0]) is None:
                continue
            insert = " ".join(next_tokens) + " "
            items.append(Completion(label=c.name, insert=insert, detail=c.description))
        # de-dup by insert (multiple subcommands may share a first next-token)
        seen: set[str] = set()
        dedup: list[Completion] = []
        for it in items:
            if it.insert not in seen:
                seen.add(it.insert)
                dedup.append(it)
        return CompletionResult(kind="commands", items=dedup, replace_from=replace_from)
