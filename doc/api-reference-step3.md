# SJTUClaw API Reference —— Step 3

## agent.memory.memory

### `Memory`

长期记忆数据。

```python
class Memory:
    def __init__(self, content: str, memory_id: str | None = None, created_at: datetime | None = None) -> None

    # Properties
    memory_id: str
    content: str
    created_at: datetime
```

## agent.memory.memory_store

### `MemoryStoreError`

Memory 存储异常。

```python
class MemoryStoreError(Exception)
```

### `MemoryStore`

持久化存储。

```python
class MemoryStore:
    def __init__(self) -> None
    def add(self, content: str) -> Memory
    def delete(self, memory_id: str) -> None
    def list(self) -> list[Memory]
    def load(self, memory_id: str) -> Memory | None
    def save(self, memory: Memory) -> None
```

## agent.context.context_builder

### `ContextBuildError`

上下文构建异常。

```python
class ContextBuildError(Exception)
```

### `ContextBuilder`

上下文构建器。

```python
class ContextBuilder:
    def __init__(self) -> None
    def build(self, session: Session) -> list[dict]
```

- `__init__`：读取 `config/system_prompt.md` 和 `config/soul.md`，缺失抛异常
- `build(session)`：返回 messages 列表，顺序为 System Prompt → Soul → Memory → Conversation

## CLI 命令

| 命令 | 说明 |
|------|------|
| `/memory add <content>` | 添加新的记忆 |
| `/memory list` | 列出所有记忆 |
| `/memory delete <id>` | 删除指定记忆 |
