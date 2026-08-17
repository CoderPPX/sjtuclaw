from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from agent.chats.Chat import Chat
from agent.context.Summary import Summary
from agent.persistence import atomicWriteJson, jsonFileLock, readJsonFile
from agent.runtime.Messages import BaseMessage


CHAT_DIR = Path("data/chats")


class ChatStoreError(Exception):
    """Raised when chat persistence operations fail."""


class ChatStore:
    """JSON persistence for workspace-free chats."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        self._dir.mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or CHAT_DIR

    def _chatPath(self, chat_id: str) -> Path:
        return self._dir / f"{chat_id}.json"

    def save(self, chat: Chat) -> None:
        data: dict[str, Any] = {
            "chat_id": chat.chatId,
            "title": chat.title,
            "messages": [m.toDict() for m in chat.conversation.getMessages()],
            "created_at": chat.createdAt.isoformat(),
            "updated_at": chat.updatedAt.isoformat(),
            "compacted_up_to": chat.compactedUpTo,
            "approval_mode": chat.approvalMode,
            "model_selection": (
                chat.modelSelection.model_dump(mode="json")
                if chat.modelSelection is not None else None
            ),
            "presented_attachment_ids": sorted(chat.presentedAttachmentIds),
        }
        if chat.summary is not None and not chat.summary.isEmpty:
            data["summary"] = {
                "content": chat.summary.content,
                "updated_at": chat.summary.updatedAt.isoformat(),
            }
        try:
            path = self._chatPath(chat.chatId)
            with jsonFileLock(path):
                current_revision = 0
                if path.exists():
                    current_revision = int(readJsonFile(path).get("revision", 0))
                if current_revision != chat.persistedRevision:
                    raise ChatStoreError(
                        f"Stale chat revision for {chat.chatId}: "
                        f"expected {chat.persistedRevision}, current {current_revision}"
                    )
                data["revision"] = current_revision + 1
                atomicWriteJson(path, data)
                chat.markPersistedRevision(current_revision + 1)
        except OSError as error:
            raise ChatStoreError(f"Failed to save chat: {error}") from error

    def load(self, chat_id: str) -> Chat:
        path = self._chatPath(chat_id)
        if not path.exists():
            raise ChatStoreError(f"Chat file not found: {path}")
        try:
            with jsonFileLock(path, exclusive=False):
                data = readJsonFile(path)
        except (OSError, json.JSONDecodeError) as error:
            raise ChatStoreError(f"Invalid chat file: {error}") from error

        chat = Chat(
            chat_id=data["chat_id"],
            title=data.get("title", "New Chat"),
            compacted_up_to=data.get("compacted_up_to", 0),
            approval_mode=data.get("approval_mode", "ask"),
            model_selection=data.get("model_selection"),
        )
        for message_data in data.get("messages", []):
            chat.conversation.addMessage(BaseMessage.fromDict(message_data))

        summary_data = data.get("summary")
        if summary_data and isinstance(summary_data, dict):
            updated_at = self._parseDate(summary_data.get("updated_at"))
            chat._summary = Summary(
                content=summary_data.get("content", ""),
                updated_at=updated_at,
            )

        created_at = self._parseDate(data.get("created_at"))
        updated_at = self._parseDate(data.get("updated_at"))
        if created_at is not None:
            chat._created_at = created_at
        if updated_at is not None:
            chat._updated_at = updated_at
        chat.markPersistedRevision(int(data.get("revision", 0)))
        for attachment_id in data.get("presented_attachment_ids", []):
            chat.markAttachmentPresented(str(attachment_id))
        return chat

    @staticmethod
    def _parseDate(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

    def delete(self, chat_id: str) -> None:
        path = self._chatPath(chat_id)
        try:
            with jsonFileLock(path):
                if not path.exists():
                    return
                path.unlink()
        except OSError as error:
            raise ChatStoreError(f"Failed to delete chat: {error}") from error

    def list(self) -> list[str]:
        if not self._dir.exists():
            return []
        return sorted(path.stem for path in self._dir.iterdir() if path.suffix == ".json")
