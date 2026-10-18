"""The ``/compact`` command (README §4.8, optional manual compaction).

Owner-scoped: ``parsed.session_id`` carries either a Session id or Chat id and
``parsed.context_type`` selects its manager. Production calls through the
PydanticAI runner so manual compaction shares the same per-owner mutex as
streaming.
Compaction failure never deletes old messages.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText


from app.runtime.commands.CommandModels import CommandOutcome
from app.runtime.commands.SlashCommand import SlashCommand


def buildCompactCommands(conversation_runner, scheduler_manager) -> list[SlashCommand]:
    def _awaitOwner(coro):
        """Drive an async owner operation from a synchronous command handler.

        The runner's per-owner mutex and interaction futures belong to the
        backend's one event loop, so the coroutine has to run there and this
        thread only waits. Running it with ``asyncio.run`` instead either raises
        from the loop thread or binds those locks to the wrong loop.
        """
        return scheduler_manager.submitCoroutine(coro).result()

    def _compact(parsed) -> CommandOutcome:
        owner_id = parsed.session_id
        context_type = parsed.context_type or "session"
        label = "Chat" if context_type == "chat" else "Session"
        if not owner_id:
            return CommandOutcome(
                kind="error",
                message=LocalizedText("command.ownerRequired", f"No active {label.lower()}.",mode={"code":f"mode.{context_type}","params":{}}),
            )
        try:
            res = _awaitOwner(conversation_runner.compactOwner(owner_type=context_type, owner_id=owner_id))
        except Exception as error:  # Runtime converts provider failures below.
            return CommandOutcome(kind="error", message=LocalizedText('errors.compactionFailed', f"Compaction failed: {error}"))

        if res.get(LocalizedText('tasks.status.failed', "failed")):
            # Summarizer failed: §4.7 honored (compacted_up_to unchanged, no
            # messages lost). Surface as an error so the user isn't misled.
            return CommandOutcome(
                kind="error",
                message=LocalizedText("errors.compactionFailed",
                    "Compaction failed: " + (res.get("error") or "the summarizer returned no usable result")),
            )
        if res["compacted"] == 0:
            lines = [LocalizedText('command.nothingToCompact', "Nothing eligible to compact.")]
        else:
            lines = [
                LocalizedText('command.contextEstimate', f"Estimated context: {res['before_tokens']} → {res['after_tokens']} tokens", before=res['before_tokens'], after=res['after_tokens']),
            ]
        if res.get("blocked"):
            lines.append(LocalizedText('command.aboveThreshold', "Still above context threshold."))
        return CommandOutcome(
            kind="result",
            result={"title": LocalizedText('command.compacted', f"{label} compacted", mode={"code":f"mode.{context_type}","params":{}}) if res["compacted"] else LocalizedText('command.unchanged', f"{label} unchanged", mode={"code":f"mode.{context_type}","params":{}}), "lines": lines},
        )

    return [
        SlashCommand(
            "compact",
            LocalizedText('command.description.compact', "Compact the current Session or Chat."),
            [],
            _compact,
        ),
    ]
