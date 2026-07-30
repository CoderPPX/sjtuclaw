"""The ``/memory`` command family (README §3.5).

Memory is cross-session, so these commands execute directly in the Runtime
(resolve calls MemoryStore) and return a ``CommandOutcome(kind="result")``. The
Gateway ``/commands/dispatch`` endpoint returns the result; no new router is
needed. The frontend renders the result payload.

  /memory add <name> <content>   -> add a long-term memory with a name
  /memory list                   -> list all memories (name + id + content)
  /memory delete <name>          -> delete a memory by name (default)
  /memory delete --id <id>       -> delete a memory by id instead
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam
from app.runtime.commands.SlashCommand import SlashCommand


def buildMemoryCommands(memory_store) -> list[SlashCommand]:
    def _add(parsed) -> CommandOutcome:
        if len(parsed.positional) < 2:
            return CommandOutcome(kind="error", message="Usage: /memory add <name> <content>")
        name = parsed.positional[0]
        content = " ".join(parsed.positional[1:]).strip()
        if not content:
            return CommandOutcome(kind="error", message="Usage: /memory add <name> <content>")
        m = memory_store.add(name, content)
        return CommandOutcome(
            kind="result",
            result={"title": "Memory added", "lines": [f"{m.name}  {m.memory_id}  {m.content}"]},
        )

    def _list(parsed) -> CommandOutcome:
        mems = memory_store.list()
        if not mems:
            return CommandOutcome(kind="result", result={"title": "Memories (0)", "lines": ["(no memories)"]})
        lines = [f"{m.name}  {m.memory_id}  {m.content}" for m in mems]
        return CommandOutcome(kind="result", result={"title": f"Memories ({len(mems)})", "lines": lines})

    def _delete(parsed) -> CommandOutcome:
        # --id overrides: delete by id. Otherwise the positional is a name.
        mid = (parsed.args.get("id") or "").strip()
        if mid:
            if memory_store.load(mid) is None:
                return CommandOutcome(kind="error", message=f"No memory with id: {mid}")
            memory_store.delete(mid)
            return CommandOutcome(
                kind="result", result={"title": "Memory deleted", "lines": [f"{mid}  (by id)"]},
            )
        if not parsed.positional:
            return CommandOutcome(
                kind="error", message="Usage: /memory delete <name>  (or /memory delete --id <id>)",
            )
        name = parsed.positional[0]
        matches = memory_store.findByName(name)
        if not matches:
            return CommandOutcome(kind="error", message=f"No memory named: {name}")
        if len(matches) > 1:
            ids = ", ".join(m.memory_id for m in matches)
            return CommandOutcome(
                kind="error",
                message=f"Multiple memories named '{name}'; use --id to disambiguate: {ids}",
            )
        m = matches[0]
        memory_store.delete(m.memory_id)
        return CommandOutcome(
            kind="result", result={"title": "Memory deleted", "lines": [f"{m.name}  {m.memory_id}"]},
        )

    return [
        SlashCommand(
            "memory add", "Add a long-term memory with a name.",
            [CommandParam("content", flag="", description="name then content (first token is the name, rest is the fact).")],
            _add,
        ),
        SlashCommand("memory list", "List all memories.", [], _list),
        SlashCommand(
            "memory delete", "Delete a memory by name (or by id with --id).",
            [
                CommandParam("name", flag="", description="Memory name (default)."),
                CommandParam("id", flag="--id", description="Delete by memory id instead of name."),
            ],
            _delete,
        ),
    ]
