# SJTUClaw API Reference —— Step 2

## agent.sessions.session

### `Session`

会话数据结构。

```python
class Session:
    def __init__(self, session_id: str | None = None, title: str = "Default") -> None

    # Properties
    session_id: str
    title: str                                    # getter & setter
    conversation: Conversation                     # getter
    created_at: datetime
    updated_at: datetime

    # Methods
    def touch(self) -> None
```

## agent.sessions.session_store

### `SessionStoreError`

Session 存储异常。

```python
class SessionStoreError(Exception)
```

### `SessionStore`

JSON 持久化存储。

```python
class SessionStore:
    def __init__(self) -> None
    def save(self, session: Session) -> None
    def load(self, session_id: str) -> Session
    def delete(self, session_id: str) -> None
    def list(self) -> list[str]
```

## agent.sessions.session_manager

### `SessionManager`

会话管理器。

```python
class SessionManager:
    def __init__(self) -> None
    def new(self) -> Session
    def switch(self, session_id: str) -> Session | None
    def list(self) -> list[Session]
    def rename(self, session_id: str, title: str) -> bool
    def delete(self, session_id: str) -> bool
    def current(self) -> Session | None
    def saveAll(self) -> None
```

## agent.runtime.chat_service（更新）

```python
class ChatService:
    def __init__(self, session_manager: SessionManager, llm_client: LLMClient) -> None
    def send(self, user_text: str) -> str
```

## CLI 命令

| 命令 | 说明 |
|------|------|
| `/session new` | 创建新 session 并切换 |
| `/session list` | 列出所有 session |
| `/session switch <id>` | 切换 session |
| `/session rename <id> <title>` | 重命名 session |
| `/session delete <id>` | 删除 session |
