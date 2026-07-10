"""The ``/compact`` command (README §4.8, optional manual compaction).

Session-scoped: reads ``parsed.session_id`` (set by the dispatcher from the
frontend's current session). Executes directly via CompactionManager.compactNow
and returns a result. Honors §4.7: compaction failure never deletes old messages
(compactNow only advances compacted_up_to after a successful summary).
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome
from app.runtime.commands.SlashCommand import SlashCommand


def buildCompactCommands(session_manager, compaction_manager) -> list[SlashCommand]:
    def _compact(parsed) -> CommandOutcome:
        sid = parsed.session_id
        if not sid:
            return CommandOutcome(kind="error", message="No active session - open a session first.")
        session = session_manager.loadOrGet(sid)
        if session is None:
            return CommandOutcome(kind="error", message=f"Session not found: {sid}")
        res = compaction_manager.compactNow(session)
        if res.get("failed"):
            # Summarizer failed: §4.7 honored (compacted_up_to unchanged, no
            # messages lost). Surface as an error so the user isn't misled.
            return CommandOutcome(
                kind="error",
                message="Compaction failed - the summarizer could not be reached. Your messages are preserved (§4.7); try again later.",
            )
        session_manager.save(sid)
        if res["compacted"] == 0:
            lines = ["Nothing to compact - the session is short enough to keep as-is."]
        else:
            lines = [
                f"Old messages compacted: {res['compacted']}",
                f"Recent messages kept: {res['recent']}",
            ]
            summary = res.get("summary", "")
            if summary:
                preview = summary if len(summary) <= 200 else summary[:200] + "..."
                lines.append("Summary: " + preview)
        return CommandOutcome(kind="result", result={"title": "Session compacted", "lines": lines})

    return [
        SlashCommand("compact", "Force-compaction of the current session (README §4.8).", [], _compact),
    ]
