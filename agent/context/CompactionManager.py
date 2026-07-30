from __future__ import annotations

from typing import Any

from agent.context.RuntimeConfig import RuntimeConfig
from agent.context.Summarizer import Summarizer
from agent.context.Summary import Summary
from agent.context.TokenEstimator import TokenEstimator
from agent.context.TurnWindow import conversationTurnSpans
from agent.providers.LLMClient import LLMError
from agent.runtime.Messages import BaseMessage, SystemMessage
from agent.tools.ToolDefinition import ToolDefinition


class CompactionManager:
    """Token-driven compaction over complete provider-safe conversation turns.

    ``keep_recent_turns`` is a preference, not an absolute fence: recent
    completed turns are retained while the context fits, but the oldest of them
    may be summarized when their token weight alone exceeds the configured
    threshold.  The newest turn is always preserved because it may still be in
    flight inside the tool loop.
    """

    def __init__(
        self,
        summarizer: Summarizer,
        token_estimator: TokenEstimator,
        runtime_config: RuntimeConfig,
    ) -> None:
        self._summarizer = summarizer
        self._token_estimator = token_estimator
        self._runtime_config = runtime_config

    def compactIfNeeded(
        self,
        session: Any,
        context_messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict:
        """Compact oldest whole turns until the request approaches its target."""
        threshold = self._runtime_config.context_compaction_threshold
        target = max(1, int(threshold * self._runtime_config.compaction_target_ratio))
        definitions = tool_definitions or []
        before = self._token_estimator.estimate(context_messages, definitions)
        if before <= threshold:
            return self._result(session, 0, before, before, False, False)

        scaffold = self._contextScaffold(session, context_messages)
        compacted_count = 0
        failed = False
        error = ""
        current = context_messages

        for _ in range(10):
            estimated = self._token_estimator.estimate(current, definitions)
            if estimated <= target:
                break
            old_turns = self._selectTurnsForBudget(
                session, scaffold, definitions, target
            )
            if not old_turns:
                break
            summarize_error = self._summarizeAndAdvance(session, old_turns)
            if summarize_error:
                failed = True
                error = summarize_error
                break
            compacted_count += len(old_turns)
            current = self._buildCompactedContext(session, scaffold)

        after = self._token_estimator.estimate(current, definitions)
        blocked = after > threshold and not self._hasCompactableTurn(session)
        return self._result(
            session, compacted_count, before, after, failed, blocked, error
        )

    def compactNow(
        self,
        session: Any,
        context_messages: list[BaseMessage] | None = None,
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict:
        """Force a useful manual compaction while preserving the newest turn.

        When already above the threshold this follows the normal token target.
        Otherwise it compacts history down to ``keep_recent_turns``; if the
        whole chat is shorter than that, it still compacts all but the newest
        complete turn so ``/compact`` is never message-count-gated.
        """
        definitions = tool_definitions or []
        context = context_messages or self._fallbackContext(session)
        scaffold = self._contextScaffold(session, context)
        threshold = self._runtime_config.context_compaction_threshold
        target = max(1, int(threshold * self._runtime_config.compaction_target_ratio))
        before = self._token_estimator.estimate(context, definitions)
        compacted_count = 0
        failed = False
        error = ""
        current = context

        if before > threshold:
            for _ in range(10):
                estimated = self._token_estimator.estimate(current, definitions)
                if estimated <= target:
                    break
                old_turns = self._selectTurnsForBudget(
                    session, scaffold, definitions, target
                )
                if not old_turns:
                    break
                summarize_error = self._summarizeAndAdvance(session, old_turns)
                if summarize_error:
                    failed = True
                    error = summarize_error
                    break
                compacted_count += len(old_turns)
                current = self._buildCompactedContext(session, scaffold)
        else:
            old_turns = self._selectTurnsForManualCompaction(session)
            if old_turns:
                summarize_error = self._summarizeAndAdvance(session, old_turns)
                if not summarize_error:
                    compacted_count += len(old_turns)
                    current = self._buildCompactedContext(session, scaffold)
                else:
                    failed = True
                    error = summarize_error

        after = self._token_estimator.estimate(current, definitions)
        blocked = after > threshold and not self._hasCompactableTurn(session)
        return self._result(
            session, compacted_count, before, after, failed, blocked, error
        )

    def _selectTurnsForBudget(
        self,
        session: Any,
        scaffold: list[BaseMessage],
        definitions: list[ToolDefinition],
        target: int,
    ) -> list[BaseMessage]:
        uncompacted = self._uncompacted(session)
        spans = conversationTurnSpans(uncompacted)
        if len(spans) <= 1:
            return []

        # First remove history older than the configured recent-turn
        # preference.  If the latest N turns themselves exceed the budget,
        # progressively cross that soft boundary while preserving the newest
        # (possibly in-flight) turn.
        keep = self._runtime_config.keep_recent_turns
        first_candidate = max(1, len(spans) - keep)
        selected_end = spans[first_candidate].start
        for span in spans[first_candidate:]:
            selected_end = span.start
            simulated = self._buildContextView(
                session, scaffold, uncompacted[selected_end:]
            )
            if self._token_estimator.estimate(simulated, definitions) <= target:
                break
        return uncompacted[:selected_end]

    def _selectTurnsForManualCompaction(self, session: Any) -> list[BaseMessage]:
        uncompacted = self._uncompacted(session)
        spans = conversationTurnSpans(uncompacted)
        if len(spans) <= 1:
            return []
        keep = self._runtime_config.keep_recent_turns
        if len(spans) > keep:
            selected_end = spans[-keep].start
        else:
            # Explicit /compact means "make room now", even in a short chat.
            selected_end = spans[-1].start
        return uncompacted[:selected_end]

    def _summarizeAndAdvance(
        self,
        session: Any,
        old_turns: list[BaseMessage],
    ) -> str:
        current_content = session.summary.content if session.summary else ""
        try:
            new_content = self._summarizer.summarize(current_content, old_turns)
        except LLMError as error:
            return str(error)[:500]
        if not isinstance(new_content, str) or not new_content.strip():
            return "Summarizer returned an empty response"

        # Keep Summary itself bounded; otherwise repeated incremental summaries
        # can eventually consume the context they are meant to save.
        max_summary_tokens = max(
            128,
            min(1024, self._runtime_config.context_compaction_threshold // 4),
        )
        new_content = self._token_estimator.truncateText(
            new_content.strip(),
            max_summary_tokens,
            marker="\n…[summary truncated to compaction budget]",
        )
        if session.summary is None:
            session.summary = Summary(content=new_content)
        else:
            session.summary.content = new_content
        session.compacted_up_to += len(old_turns)
        return ""

    def _contextScaffold(
        self,
        session: Any,
        context_messages: list[BaseMessage],
    ) -> list[BaseMessage]:
        """Keep fixed prompt/memory/attachment messages across re-estimation."""
        history_ids = {
            id(message) for message in session.conversation.getMessages()
        }
        return [
            message
            for message in context_messages
            if id(message) not in history_ids
            and not (
                isinstance(message, SystemMessage)
                and isinstance(message.content, str)
                and message.content.startswith("[Summary] ")
            )
        ]

    def _buildCompactedContext(
        self,
        session: Any,
        scaffold: list[BaseMessage],
    ) -> list[BaseMessage]:
        return self._buildContextView(session, scaffold, self._uncompacted(session))

    @staticmethod
    def _buildContextView(
        session: Any,
        scaffold: list[BaseMessage],
        recent: list[BaseMessage],
    ) -> list[BaseMessage]:
        messages = list(scaffold)
        if session.summary and not session.summary.is_empty:
            messages.append(SystemMessage(content=f"[Summary] {session.summary.content}"))
        messages.extend(recent)
        return messages

    @staticmethod
    def _uncompacted(session: Any) -> list[BaseMessage]:
        messages = session.conversation.getMessages()
        cursor = min(max(0, session.compacted_up_to), len(messages))
        return messages[cursor:]

    def _fallbackContext(self, session: Any) -> list[BaseMessage]:
        return self._buildContextView(session, [], self._uncompacted(session))

    def _hasCompactableTurn(self, session: Any) -> bool:
        return len(conversationTurnSpans(self._uncompacted(session))) > 1

    @staticmethod
    def _result(
        session: Any,
        compacted: int,
        before_tokens: int,
        after_tokens: int,
        failed: bool,
        blocked: bool,
        error: str = "",
    ) -> dict:
        recent = len(session.conversation.getMessages()) - session.compacted_up_to
        return {
            "compacted": compacted,
            "recent": recent,
            "summary": session.summary.content if session.summary else "",
            "before_tokens": before_tokens,
            "after_tokens": after_tokens,
            "failed": failed,
            "blocked": blocked,
            "error": error,
        }
