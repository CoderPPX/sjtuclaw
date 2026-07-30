# Chat API Reference

## Python

### `agent.chats.Chat`

独立的无 workspace 对话对象。公开标识为 `chat_id`，包含标题、Conversation、时间戳、Summary、压缩游标和已呈现附件 ID。

### `agent.chats.ChatStore`

```python
save(chat: Chat) -> None
load(chat_id: str) -> Chat
delete(chat_id: str) -> None
list() -> list[str]
```

默认目录：`data/chats/`。持久化 JSON 不包含 workspace 字段。

### `agent.chats.ChatManager`

```python
new(title: str = "New Chat") -> Chat
loadOrGet(chat_id: str) -> Chat | None
switch(chat_id: str) -> Chat | None
list() -> list[Chat]
rename(chat_id: str, title: str) -> bool
delete(chat_id: str) -> bool
save(chat_id: str) -> bool
saveAll() -> None
```

### `AgentRuntime`

```python
runChat(chat_id: str, user_message: str) -> str
runChatStream(chat_id: str, user_message: str, on_event) -> str
```

这两个入口不接受 skill，也不绑定 workspace。

## Gateway

### Chat CRUD

| Method | Path | Body |
|---|---|---|
| GET | `/chats` | - |
| POST | `/chats` | `{"title":"New Chat"}` |
| GET | `/chats/{chat_id}` | - |
| PATCH | `/chats/{chat_id}` | `{"title":"Renamed"}` |
| DELETE | `/chats/{chat_id}` | - |

Chat response 包含 `chat_id/title/created_at/updated_at/message_count/compacted_up_to/messages`，不包含 workspace。

### 对话

Chat 请求：

```json
{
  "context_type": "chat",
  "chat_id": "<uuid>",
  "message": "你好",
  "stream": true
}
```

Session 的旧请求 `{"session_id":"...","message":"..."}` 继续兼容。Chat 请求如果携带 skill 会返回校验错误。

### 附件与预览

Chat 使用 `chat_id` query：

```text
POST   /attachments?chat_id=<id>
GET    /attachments?chat_id=<id>
GET    /attachments/{attachment_id}?chat_id=<id>
DELETE /attachments/{attachment_id}?chat_id=<id>
GET    /attachments/{attachment_id}/preview?chat_id=<id>
```

所有附件与预览端点都要求 `session_id`、`chat_id` 恰好提供一个。
