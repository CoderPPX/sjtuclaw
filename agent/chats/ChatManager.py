from __future__ import annotations

from copy import copy
import sys

from agent.chats.Chat import Chat
from agent.chats.ChatStore import ChatStore, ChatStoreError
from agent.conversations.ConversationRepository import ConversationRepository
from agent.conversations.HistoryCodec import historyToLegacyMessages
from agent.context.Summary import Summary
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.HistoryCodec import historyToLegacyMessages, legacyMessagesToHistory


class ChatManager:
    """Creates and manages workspace-free Chat objects."""

    def __init__(self, store: ChatStore | None = None, model_selection_factory=None, repository: ConversationRepository | None = None) -> None:
        self._store = store or ChatStore()
        self._chats: dict[str, Chat] = {}
        self._current_chat_id: str | None = None
        self._cleaners: list = []
        self._model_selection_factory = model_selection_factory
        self._repository = repository
        self._loadExistingChats()

    def registerChatCleaner(self, cleaner) -> None:
        """Register a cleaner exposing deleteForSession(owner_id)."""
        self._cleaners.append(cleaner)

    def _loadExistingChats(self) -> None:
        for chat_id in self._store.list():
            if self._repository is not None and self._repository.isTombstonedSync("chat", chat_id):
                continue
            try:
                self._chats[chat_id] = self._store.load(chat_id)
            except ChatStoreError as error:
                print(
                    f"Warning: Failed to load chat {chat_id[:8]}...: {error}",
                    file=sys.stderr,
                )
        if self._repository is not None:
            for record in self._repository.listSync("chat"):
                self._chats[record.owner_id] = self._chatFromRecord(record)
        if self._chats:
            self._current_chat_id = next(iter(self._chats))

    def new(self, title: str = "New Chat", model_selection=None) -> Chat:
        clean_title = title.strip() if title else ""
        selection = model_selection
        if selection is None and self._model_selection_factory is not None:
            selection = self._model_selection_factory()
        chat = Chat(
            title=clean_title or "New Chat", model_selection=selection
        )
        self._chats[chat.chatId] = chat
        self._current_chat_id = chat.chatId
        if self._repository is not None:
            self._repository.createSync(self._recordFromChat(chat))
        else:
            self._store.save(chat)
        return chat

    def updateModelSelection(self, chat_id: str, selection) -> bool:
        return self.updateMetadata(chat_id, model_selection=selection) is not None

    def updateMetadata(self, chat_id: str, title=None, model_selection=None) -> Chat | None:
        """Persist metadata before publishing the updated in-memory object."""
        chat = self.loadOrGet(chat_id)
        if chat is None:
            return None
        candidate = copy(chat)
        if title is not None:
            candidate.title = title
        if model_selection is not None:
            candidate.modelSelection = model_selection
        if self._repository is not None:
            updated = self._repository.updateSync(
                self._recordFromChat(candidate),
                chat.persistedRevision,
            )
            candidate.markPersistedRevision(updated.version)
        else:
            self._store.save(candidate)
        # Preserve object identity: an active runtime may already hold this
        # Chat even while a harmless title update is persisted.
        chat.__dict__.update(candidate.__dict__)
        return chat

    def loadOrGet(self, chat_id: str) -> Chat | None:
        if chat_id not in self._chats:
            try:
                self._chats[chat_id] = self._store.load(chat_id)
            except ChatStoreError:
                if self._repository is None:
                    return None
                record = self._repository.getSync("chat", chat_id)
                if record is None:
                    return None
                chat = Chat(
                    chat_id=record.owner_id,
                    title=record.title,
                    compacted_up_to=record.compacted_up_to,
                    approval_mode=record.approval_mode,
                    model_selection=record.model_selection,
                )
                chat.conversation._messages = historyToLegacyMessages(record.history)  # noqa: SLF001
                chat._created_at = record.created_at  # noqa: SLF001
                chat._updated_at = record.updated_at  # noqa: SLF001
                if record.summary:
                    chat._summary = Summary(content=record.summary)  # noqa: SLF001
                for attachment_id in record.presented_attachment_ids:
                    chat.markAttachmentPresented(attachment_id)
                chat.markPersistedRevision(record.version)
                self._chats[chat_id] = chat
        return self._chats[chat_id]

    def switch(self, chat_id: str) -> Chat | None:
        chat = self.loadOrGet(chat_id)
        if chat is None:
            return None
        self._current_chat_id = chat_id
        chat.touch()
        return chat

    def list(self) -> list[Chat]:
        return sorted(self._chats.values(), key=lambda chat: chat.createdAt)

    def rename(self, chat_id: str, title: str) -> bool:
        chat = self._chats.get(chat_id)
        clean_title = title.strip()
        if chat is None or not clean_title:
            return False
        if any(
            item.chatId != chat_id and item.title == clean_title
            for item in self._chats.values()
        ):
            return False
        chat.title = clean_title
        self.save(chat_id)
        return True

    def renameChat(self, chat_id: str, new_name: str) -> bool:
        return self.rename(chat_id, new_name)

    def delete(self, chat_id: str) -> bool:
        if chat_id not in self._chats:
            return False
        del self._chats[chat_id]
        if self._repository is not None:
            self._repository.deleteSync("chat", chat_id)
        else:
            self._store.delete(chat_id)
        for cleaner in self._cleaners:
            try:
                cleaner.deleteForSession(chat_id)
            except Exception as error:  # noqa: BLE001 - best-effort cleanup
                print(
                    f"Warning: chat cleanup failed for {chat_id[:8]}...: {error}",
                    file=sys.stderr,
                )
        if self._current_chat_id == chat_id:
            self._current_chat_id = next(iter(self._chats), None)
        return True

    def deleteLegacy(self, chat_id: str) -> None:
        """Remove the legacy JSON/cache after a repository-backed delete.

        Repository-backed Gateway deletes are authoritative in SQLite, but
        legacy JSON must also disappear or startup migration can resurrect the
        conversation on the next process launch.
        """
        self._chats.pop(chat_id, None)
        self._store.delete(chat_id)
        for cleaner in self._cleaners:
            try:
                cleaner.deleteForSession(chat_id)
            except Exception as error:
                print(f"Warning: chat cleanup failed for {chat_id[:8]}...: {error}", file=sys.stderr)

    def current(self) -> Chat | None:
        if self._current_chat_id is None:
            return None
        return self._chats.get(self._current_chat_id)

    def save(self, chat_id: str) -> bool:
        chat = self._chats.get(chat_id)
        if chat is None:
            return False
        try:
            if self._repository is not None:
                record = self._recordFromChat(chat)
                updated = self._repository.updateSync(record, chat.persistedRevision)
                chat.markPersistedRevision(updated.version)
            else:
                self._store.save(chat)
            return True
        except ChatStoreError:
            return False

    def saveAll(self) -> None:
        failed: list[str] = []
        for chat in self._chats.values():
            try:
                self.save(chat.chatId)
            except ChatStoreError as error:
                failed.append(f"{chat.chatId[:8]}...: {error}")
        if failed:
            print(f"Warning: Failed to save {len(failed)} chat(s)", file=sys.stderr)

    @staticmethod
    def _recordFromChat(chat: Chat) -> ConversationRecord:
        return ConversationRecord(
            owner_type="chat",
            owner_id=chat.chatId,
            title=chat.title,
            approval_mode=chat.approvalMode,
            model_selection=(
                chat.modelSelection.model_dump(mode="json")
                if chat.modelSelection is not None else None
            ),
            history=legacyMessagesToHistory(chat.conversation.getMessages()),
            summary=chat.summary.content if chat.summary else "",
            compacted_up_to=chat.compactedUpTo,
            presented_attachment_ids=sorted(chat.presentedAttachmentIds),
            created_at=chat.createdAt,
            updated_at=chat.updatedAt,
            version=chat.persistedRevision,
        )

    @staticmethod
    def _chatFromRecord(record: ConversationRecord) -> Chat:
        chat = Chat(
            chat_id=record.owner_id,
            title=record.title,
            compacted_up_to=record.compacted_up_to,
            approval_mode=record.approval_mode,
            model_selection=record.model_selection,
        )
        chat.conversation._messages = historyToLegacyMessages(record.history)  # noqa: SLF001
        chat._created_at = record.created_at  # noqa: SLF001
        chat._updated_at = record.updated_at  # noqa: SLF001
        if record.summary:
            chat._summary = Summary(content=record.summary)  # noqa: SLF001
        for attachment_id in record.presented_attachment_ids:
            chat.markAttachmentPresented(attachment_id)
        chat.markPersistedRevision(record.version)
        return chat
