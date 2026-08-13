from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
import time

from agent.ask.AskRequest import AskRequest
from agent.ask.AskStore import AskStore


class AskManager:
    """Create and resolve agent->user questions (the ``ask_user`` tool).

    Mirrors ApprovalManager's transport: in CLI mode (``interactive``) the
    question is prompted synchronously via ``input()``; in Gateway mode the
    request stays ``pending`` and the run blocks in ``waitForAnswer()``, a
    cooperative poll of the file store, until the user answers via
    ``/asks/{id}/answer`` (HTTP writes state; the suspended thread polls it).
    """

    def __init__(self, timeout_seconds: int = 300, root: Path | None = None) -> None:
        self._store: AskStore = AskStore(root=root)
        self._interactive: bool = True  # CLI mode by default
        self._timeout_seconds: int = timeout_seconds

    @property
    def interactive(self) -> bool:
        return self._interactive

    @interactive.setter
    def interactive(self, value: bool) -> None:
        self._interactive = value

    @property
    def timeoutSeconds(self) -> int:
        return self._timeout_seconds

    def createAsk(
        self,
        session_id: str,
        tool_call_id: str,
        question: str,
        options: list[str] | None = None,
        allow_chat: bool = True,
    ) -> AskRequest:
        """Create a pending ask. In CLI mode prompts via input() synchronously."""
        clean_question = str(question or "").strip()
        if not clean_question:
            raise ValueError("ask_user question must not be empty")
        clean_options = [str(o).strip() for o in (options or []) if str(o).strip()]
        ask = AskRequest(
            session_id=session_id,
            tool_call_id=tool_call_id,
            question=clean_question,
            options=clean_options,
            allow_chat=bool(allow_chat),
        )
        self._store.save(ask)
        if self._interactive:
            # CLI: synchronous question. A bare number maps to the numbered
            # option; free text is allowed unless options are exclusive.
            try:
                answer = input(self._askPrompt(clean_question, clean_options)).strip()
                self._applyAnswer(ask, answer)
            except (EOFError, KeyboardInterrupt):
                ask.status = "aborted"
                self._store.save(ask)
            except ValueError:
                ask.status = "aborted"
                self._store.save(ask)
                raise
        # Gateway mode: stays pending, returns to caller
        self._store.save(ask)
        return ask

    def answer(self, ask_id: str, answer: str) -> AskRequest | None:
        """Record the user's answer. Returns None if the ask is unknown.

        Raises ValueError when the ask declares exclusive options and the
        answer matches none of them (the gateway maps this to HTTP 400).
        """
        ask = self._store.load(ask_id)
        if ask is None:
            return None
        self._applyAnswer(ask, str(answer or "").strip())
        self._store.save(ask)
        return ask

    def _applyAnswer(self, ask: AskRequest, answer: str) -> None:
        if ask.options:
            try:
                index = int(answer) - 1
                if 0 <= index < len(ask.options):
                    answer = ask.options[index]
            except (TypeError, ValueError):
                pass
            if not ask.allowChat and answer not in ask.options:
                raise ValueError(f"Answer must be one of: {', '.join(ask.options)}")
        ask.status = "answered"
        ask.answer = answer
        ask._answered_at = datetime.now(timezone.utc)  # noqa: SLF001 - same package

    def _askPrompt(self, question: str, options: list[str]) -> str:
        if options:
            numbered = "\n".join(f"  {i + 1}. {option}" for i, option in enumerate(options))
            return f"[claw] {question}\n{numbered}\n> "
        return f"[claw] {question}\n> "

    def waitForAnswer(
        self,
        ask_id: str,
        poll_interval: float = 0.3,
        cancel_event: Event | None = None,
    ) -> AskRequest | None:
        """Block the run thread until the ask is answered (cooperative poll).

        Returns the now-answered ask, the still-pending original if the abort
        event was signalled, or None if the file vanished. Mirrors
        ApprovalManager.waitForDecision.
        """
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return self._store.load(ask_id)
            self.expireDue()
            ask = self._store.load(ask_id)
            if ask is None or ask.status != "pending":
                return ask
            if cancel_event is not None:
                cancel_event.wait(timeout=poll_interval)
            else:
                time.sleep(poll_interval)

    def expireDue(self) -> int:
        """Mark pending asks older than the timeout as expired (lazy, no thread)."""
        if self._timeout_seconds <= 0:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=self._timeout_seconds)
        n = 0
        for ask in self._store.listPending():
            if ask.createdAt < cutoff:
                ask.status = "expired"
                self._store.save(ask)
                n += 1
        return n

    def get(self, ask_id: str) -> AskRequest | None:
        self.expireDue()
        return self._store.load(ask_id)

    def listPending(self) -> list[AskRequest]:
        self.expireDue()
        return self._store.listPending()

    def listAll(self) -> list[AskRequest]:
        self.expireDue()
        return self._store.listAll()

    def deleteForSession(self, session_id: str) -> None:
        self._store.deleteForSession(session_id)
