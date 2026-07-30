from __future__ import annotations

import sys

from agent.chats.Chat import Chat
from agent.chats.ChatStore import ChatStore, ChatStoreError


class ChatManager:
    """Creates and manages workspace-free Chat objects."""

    def __init__(self, store: ChatStore | None = None) -> None:
        self._store = store or ChatStore()
        self._chats: dict[str, Chat] = {}
        self._current_chat_id: str | None = None
        self._cleaners: list = []
        self._loadExistingChats()

    def registerChatCleaner(self, cleaner) -> None:
        """Register a cleaner exposing deleteForSession(owner_id)."""
        self._cleaners.append(cleaner)

    def _loadExistingChats(self) -> None:
        for chat_id in self._store.list():
            try:
                self._chats[chat_id] = self._store.load(chat_id)
            except ChatStoreError as error:
                print(
                    f"Warning: Failed to load chat {chat_id[:8]}...: {error}",
                    file=sys.stderr,
                )
        if self._chats:
            self._current_chat_id = next(iter(self._chats))

    def new(self, title: str = "New Chat") -> Chat:
        clean_title = title.strip() if title else ""
        chat = Chat(title=clean_title or "New Chat")
        self._chats[chat.chat_id] = chat
        self._current_chat_id = chat.chat_id
        self._store.save(chat)
        return chat

    def loadOrGet(self, chat_id: str) -> Chat | None:
        if chat_id not in self._chats:
            try:
                self._chats[chat_id] = self._store.load(chat_id)
            except ChatStoreError:
                return None
        return self._chats[chat_id]

    def switch(self, chat_id: str) -> Chat | None:
        chat = self.loadOrGet(chat_id)
        if chat is None:
            return None
        self._current_chat_id = chat_id
        chat.touch()
        return chat

    def list(self) -> list[Chat]:
        return sorted(self._chats.values(), key=lambda chat: chat.created_at)

    def rename(self, chat_id: str, title: str) -> bool:
        chat = self._chats.get(chat_id)
        clean_title = title.strip()
        if chat is None or not clean_title:
            return False
        if any(
            item.chat_id != chat_id and item.title == clean_title
            for item in self._chats.values()
        ):
            return False
        chat.title = clean_title
        self._store.save(chat)
        return True

    def renameChat(self, chat_id: str, new_name: str) -> bool:
        return self.rename(chat_id, new_name)

    def delete(self, chat_id: str) -> bool:
        if chat_id not in self._chats:
            return False
        del self._chats[chat_id]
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

    def current(self) -> Chat | None:
        if self._current_chat_id is None:
            return None
        return self._chats.get(self._current_chat_id)

    def save(self, chat_id: str) -> bool:
        chat = self._chats.get(chat_id)
        if chat is None:
            return False
        try:
            self._store.save(chat)
            return True
        except ChatStoreError:
            return False

    def saveAll(self) -> None:
        failed: list[str] = []
        for chat in self._chats.values():
            try:
                self._store.save(chat)
            except ChatStoreError as error:
                failed.append(f"{chat.chat_id[:8]}...: {error}")
        if failed:
            print(f"Warning: Failed to save {len(failed)} chat(s)", file=sys.stderr)
