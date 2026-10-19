"""Repository-only lifecycle. No cache, JSON writes or global current owner."""
from __future__ import annotations

from agent.UserMessages import LocalizedText
import logging
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4
from agent.conversations.Conversation import ConversationRecord, ConversationType
from agent.conversations.ConversationRepository import ConversationRepository, ConversationNotFoundError
from agent.approval.PermissionsConfig import VALID_MODES


class ConversationService:
    def __init__(self, repository: ConversationRepository, owner_type: ConversationType,
                 model_selection_factory: Callable[[], Any] | None = None) -> None:
        self.repository = repository
        self.owner_type = owner_type
        self._selection_factory = model_selection_factory
        self._cleaners: list[Any] = []

    def registerCleaner(self, cleaner: Any) -> None:
        self._cleaners.append(cleaner)

    def new(self, title: str = "", *, workspace_path: str | None = None, model_selection: Any = None) -> ConversationRecord:
        if self.owner_type == "session":
            if not workspace_path or not Path(workspace_path).expanduser().is_dir():
                raise ValueError(LocalizedText('errors.workspaceInvalid', "Workspace must be an existing directory"))
            workspace_path = str(Path(workspace_path).expanduser().resolve())
        elif workspace_path is not None:
            raise ValueError(LocalizedText('errors.workspaceInvalid', "Chat cannot have a workspace"))
        selection = model_selection
        if selection is None and self._selection_factory is not None:
            selection = self._selection_factory()
        if hasattr(selection, "model_dump"):
            selection = selection.model_dump(mode="json")
        record = ConversationRecord(owner_type=self.owner_type, owner_id=str(uuid4()),
            title=title.strip() or f"New {self.owner_type.title()}", workspace_path=workspace_path, model_selection=selection)
        return self.repository.createSync(record)

    def loadOrGet(self, owner_id: str) -> ConversationRecord | None:
        return self.repository.getSync(self.owner_type, owner_id)

    def list(self) -> list[ConversationRecord]:
        return self.repository.listSync(self.owner_type)

    def updateMetadata(self, owner_id: str, *, title: str | None = None, model_selection: Any = None) -> ConversationRecord | None:
        record = self.loadOrGet(owner_id)
        if record is None:
            return None
        if title is not None:
            if not title.strip():
                raise ValueError(LocalizedText('errors.titleRequired', "Title must not be empty"))
            record.title = title.strip()
        if model_selection is not None:
            record.model_selection = model_selection.model_dump(mode="json") if hasattr(model_selection, "model_dump") else model_selection
        return self.repository.updateMetadataSync(self.owner_type, owner_id, title=title,
                                                  model_selection=record.model_selection if model_selection is not None else None)

    def setApprovalMode(self, owner_id: str, mode: str) -> bool:
        if mode not in VALID_MODES:
            raise ValueError(LocalizedText('errors.permissionInvalid', f"Invalid permission mode: {mode}"))
        try:
            self.repository.setApprovalModeSync(self.owner_type, owner_id, mode)
        except ConversationNotFoundError:
            return False
        return True

    def rename(self, owner_id: str, title: str) -> bool:
        if any(row.owner_id != owner_id and row.title == title for row in self.list()):
            return False
        return self.updateMetadata(owner_id, title=title) is not None

    def delete(self, owner_id: str) -> bool:
        if not self.repository.deleteSync(self.owner_type, owner_id):
            return False
        self.cleanup(owner_id)
        return True

    def cleanup(self, owner_id: str) -> None:
        for cleaner in self._cleaners:
            try:
                cleaner.deleteForSession(owner_id)
            except Exception:
                logging.getLogger(__name__).exception("Failed cleaning %s:%s", self.owner_type, owner_id)
