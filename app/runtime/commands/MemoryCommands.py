"""The ``/memory`` command family (README §3.5).

Memory is cross-session, so these commands execute directly in the Runtime
(resolve calls MemoryStore) and return a ``CommandOutcome(kind="result")``. The
Gateway ``/commands/dispatch`` endpoint returns the result; no new router is
needed. The frontend renders the result payload.

  /memory add <content>   -> add a long-term memory
  /memory list            -> list all memories
  /memory delete <id>     -> delete a memory
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam
from app.runtime.commands.SlashCommand import SlashCommand


def buildMemoryCommands(memory_store) -> list[SlashCommand]:
    def _add(parsed) -> CommandOutcome:
        content = " ".join(parsed.positional).strip()
        if not content:
            return CommandOutcome(kind="error", message="Usage: /memory add <content>")
        m = memory_store.add(content)
        return CommandOutcome(kind="result", result={"title": "Memory added", "lines": [f"{m.memory_id}  {m.content}"]})

    def _list(parsed) -> CommandOutcome:
        mems = memory_store.list()
        if not mems:
            return CommandOutcome(kind="result", result={"title": "Memories (0)", "lines": ["(no memories)"]})
        lines = [f"{m.memory_id}  {m.content}" for m in mems]
        return CommandOutcome(kind="result", result={"title": f"Memories ({len(mems)})", "lines": lines})

    def _delete(parsed) -> CommandOutcome:
        if not parsed.positional:
            return CommandOutcome(kind="error", message="Usage: /memory delete <memoryId>")
        mid = parsed.positional[0]
        if memory_store.load(mid) is None:
            return CommandOutcome(kind="error", message=f"No memory with id: {mid}")
        memory_store.delete(mid)
        return CommandOutcome(kind="result", result={"title": "Memory deleted", "lines": [mid]})

    return [
        SlashCommand(
            "memory add", "Add a long-term memory.",
            [CommandParam("content", flag="", description="Memory content (quote if it has spaces).")],
            _add,
        ),
        SlashCommand("memory list", "List all memories.", [], _list),
        SlashCommand(
            "memory delete", "Delete a memory by id.",
            [CommandParam("memoryId", flag="", description="Memory id.")],
            _delete,
        ),
    ]
