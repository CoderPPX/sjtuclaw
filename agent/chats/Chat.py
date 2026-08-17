from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING
import uuid

from agent.runtime.Conversation import Conversation

if TYPE_CHECKING:
    from agent.context.Summary import Summary
    from agent.providers.ModelConfig import ModelSelection


class Chat:
    """A persistent conversation with no workspace or filesystem authority."""

    def __init__(
        self,
        chat_id: str | None = None,
        title: str = "New Chat",
        compacted_up_to: int = 0,
        approval_mode: str = "ask",
        model_selection: "ModelSelection | dict | None" = None,
    ) -> None:
        self._chat_id = chat_id or str(uuid.uuid4())
        self._title = title
        self._conversation = Conversation()
        self._created_at = datetime.now(timezone.utc)
        self._updated_at = datetime.now(timezone.utc)
        self._summary: Summary | None = None
        self._compacted_up_to = compacted_up_to
        # Permission mode persisted with the chat (ask/accept_edits/plan/full),
        # applied to the shared ApprovalManager when the chat is activated.
        self._approval_mode = approval_mode
        if model_selection is None:
            self._model_selection = None
        else:
            from agent.providers.ModelConfig import selectionFrom
            self._model_selection = selectionFrom(model_selection)
        self._presented_attachment_ids: set[str] = set()
        self._persisted_revision: int = 0

    @property
    def chatId(self) -> str:
        return self._chat_id

    @property
    def sessionId(self) -> str:
        """Internal owner-id compatibility for shared context services."""
        return self._chat_id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = value
        self.touch()

    @property
    def conversation(self) -> Conversation:
        return self._conversation

    @property
    def createdAt(self) -> datetime:
        return self._created_at

    @property
    def updatedAt(self) -> datetime:
        return self._updated_at

    @property
    def summary(self) -> Summary | None:
        return self._summary

    @summary.setter
    def summary(self, value: Summary | None) -> None:
        self._summary = value
        self.touch()

    @property
    def compactedUpTo(self) -> int:
        return self._compacted_up_to

    @compactedUpTo.setter
    def compactedUpTo(self, value: int) -> None:
        if value < 0:
            raise ValueError("compacted_up_to must be non-negative")
        self._compacted_up_to = value
        self.touch()

    @property
    def approvalMode(self) -> str:
        return self._approval_mode

    @approvalMode.setter
    def approvalMode(self, value: str) -> None:
        self._approval_mode = value
        self.touch()

    @property
    def modelSelection(self) -> "ModelSelection | None":
        return self._model_selection

    @modelSelection.setter
    def modelSelection(self, value: "ModelSelection | dict | None") -> None:
        from agent.providers.ModelConfig import selectionFrom
        self._model_selection = selectionFrom(value)
        self.touch()

    @property
    def presentedAttachmentIds(self) -> set[str]:
        return self._presented_attachment_ids

    def markAttachmentPresented(self, attachment_id: str) -> None:
        self._presented_attachment_ids.add(attachment_id)

    @property
    def persistedRevision(self) -> int:
        return self._persisted_revision

    def markPersistedRevision(self, revision: int) -> None:
        self._persisted_revision = max(0, int(revision))

    @property
    def selectedSkill(self) -> None:
        """Chats never carry selected-skill state."""
        return None

    def touch(self) -> None:
        self._updated_at = datetime.now(timezone.utc)
