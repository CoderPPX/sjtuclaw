from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import TYPE_CHECKING

from agent.runtime.Conversation import Conversation

if TYPE_CHECKING:
    from agent.context.Summary import Summary
    from agent.providers.ModelConfig import ModelSelection


class Session:
    """Represents a single conversation session.

    Each session has its own Conversation instance for message history,
    along with metadata like title, creation time, and compaction state.
    """

    def __init__(
        self,
        session_id: str | None = None,
        title: str = "Default",
        workspace_path: str = "",
        compacted_up_to: int = 0,
        approval_mode: str = "ask",
        model_selection: "ModelSelection | dict | None" = None,
    ) -> None:
        self._session_id = session_id or str(uuid.uuid4())
        self._title = title
        self._workspace_path = workspace_path
        self._conversation = Conversation()
        self._created_at = datetime.now(timezone.utc)
        self._updated_at = datetime.now(timezone.utc)
        self._summary: Summary | None = None
        self._compacted_up_to = compacted_up_to
        # Permission mode persisted with the session (ask/accept_edits/plan/full).
        # Applied to the shared ApprovalManager when the session is activated, so
        # each session remembers its own approval mode across restarts.
        self._approval_mode = approval_mode
        if model_selection is None:
            self._model_selection = None
        else:
            from agent.providers.ModelConfig import selectionFrom
            self._model_selection = selectionFrom(model_selection)
        # Attachment ids already presented into the conversation (once each).
        # Persisted so compaction/restart never re-inlines an attachment.
        self._presented_attachment_ids: set[str] = set()
        self._persisted_revision: int = 0
        # Transient (not persisted): the skill selected for the current turn.
        # Lives on the session (per-run), not on a shared singleton, so
        # concurrent runs don't race on skill context (audit R1).
        self._selected_skill: str | None = None
        self._skill_usage_records: list[dict] = []

    @property
    def sessionId(self) -> str:
        return self._session_id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def workspacePath(self) -> str:
        """Immutable filesystem path bound at session creation.

        A session's workspace is fixed when the session is created and can
        never change afterwards — there is intentionally no setter.
        """
        return self._workspace_path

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
        self._updated_at = datetime.now(timezone.utc)

    @property
    def compactedUpTo(self) -> int:
        return self._compacted_up_to

    @compactedUpTo.setter
    def compactedUpTo(self, value: int) -> None:
        if value < 0:
            raise ValueError("compacted_up_to must be non-negative")
        self._compacted_up_to = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def approvalMode(self) -> str:
        return self._approval_mode

    @approvalMode.setter
    def approvalMode(self, value: str) -> None:
        self._approval_mode = value
        self._updated_at = datetime.now(timezone.utc)

    @property
    def modelSelection(self) -> "ModelSelection | None":
        return self._model_selection

    @modelSelection.setter
    def modelSelection(self, value: "ModelSelection | dict | None") -> None:
        from agent.providers.ModelConfig import selectionFrom
        self._model_selection = selectionFrom(value)
        self._updated_at = datetime.now(timezone.utc)

    @property
    def presentedAttachmentIds(self) -> set[str]:
        return self._presented_attachment_ids

    def markAttachmentPresented(self, attachment_id: str) -> None:
        """Record that an attachment's content has been presented into the
        conversation (so it is never re-inlined)."""
        self._presented_attachment_ids.add(attachment_id)

    @property
    def persistedRevision(self) -> int:
        return self._persisted_revision

    def markPersistedRevision(self, revision: int) -> None:
        self._persisted_revision = max(0, int(revision))

    @property
    def selectedSkill(self) -> str | None:
        return self._selected_skill

    @selectedSkill.setter
    def selectedSkill(self, value: str | None) -> None:
        self._selected_skill = value

    @property
    def skillUsageRecords(self) -> list[dict]:
        return self._skill_usage_records

    def addSkillUsageRecord(self, record: dict) -> None:
        self._skill_usage_records.append(dict(record))

    def touch(self) -> None:
        """Update the updated_at timestamp."""
        self._updated_at = datetime.now(timezone.utc)
