from agent.sessions.session import Session
from agent.context.summary import Summary
from agent.context.summarizer import Summarizer
from agent.context.token_estimator import TokenEstimator
from agent.context.runtime_config import RuntimeConfig
from agent.providers.llm_client import LLMError


class CompactionManager:
    """Manages context compaction based on token count thresholds.

    The compaction process:
    1. Estimate tokens for the full context
    2. If over threshold, select old turns to compact
    3. Call Summarizer to merge old turns into Summary
    4. Mark those turns as compacted (no physical deletion)
    5. Re-estimate; repeat if still over threshold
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
        session: Session,
        context_messages: list[dict],
    ) -> None:
        """Check token count and compact if necessary.

        Args:
            session: The session to compact.
            context_messages: The full context messages to check token count on.

        Note:
            Conversation history is never physically deleted. Only the
            compacted_up_to index is advanced, and a Summary is maintained.
        """
        threshold = self._runtime_config.context_compaction_threshold
        keep_turns = self._runtime_config.keep_recent_turns

        # Keep compacting in batches until under threshold
        max_iterations = 10
        for _ in range(max_iterations):
            estimated = self._token_estimator.estimate(context_messages)
            if estimated <= threshold:
                break

            old_turns, _ = self._selectTurnsForCompaction(
                session, keep_turns, context_messages
            )
            if not old_turns:
                break

            current_content = session.summary.content if session.summary else ""
            try:
                new_content = self._summarizer.summarize(current_content, old_turns)
            except LLMError:
                # Summary failed; keep old state, try again next time
                break

            # Update summary
            if session.summary is None:
                session.summary = Summary(content=new_content)
            else:
                session.summary.content = new_content

            # Mark old turns as compacted (advance the pointer)
            session.compacted_up_to = len(old_turns)

            # Rebuild context_messages for re-check
            context_messages = self._buildCompactedContext(session)

    def _selectTurnsForCompaction(
        self,
        session: Session,
        keep_turns: int,
        context_messages: list[dict],
    ) -> tuple[list[dict], list[dict]]:
        """Select old turns for compaction and return (old_turns, recent_turns).

        Old turns are those outside the recent window that haven't been
        compacted yet. Returns empty old_turns if nothing to compact.
        """
        conversation = session.conversation
        all_msgs = conversation.messages()
        compacted_up_to = session.compacted_up_to

        # Uncompacted messages
        uncompacted = all_msgs[compacted_up_to:]

        # Determine recent window size (in messages, not turns)
        recent_msg_count = keep_turns * 2

        if len(uncompacted) <= recent_msg_count:
            return [], uncompacted

        old = uncompacted[:len(uncompacted) - recent_msg_count]
        recent = uncompacted[len(uncompacted) - recent_msg_count:]
        return old, recent

    def _buildCompactedContext(self, session: Session) -> list[dict]:
        """Build a compacted context view for token estimation."""
        messages: list[dict] = []
        if session.summary and not session.summary.is_empty:
            messages.append({
                "role": "system",
                "content": f"[Summary] {session.summary.content}",
            })
        uncompacted = session.conversation.messages()[session.compacted_up_to:]
        messages.extend(uncompacted)
        return messages
