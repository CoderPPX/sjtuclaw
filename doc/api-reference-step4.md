# SJTUClaw API Reference —— Step 4

## agent.context.summary

### `Summary`

会话摘要。

```python
class Summary:
    def __init__(self, content: str = "", updated_at: datetime | None = None) -> None

    # Properties
    content: str         # getter & setter
    updated_at: datetime
    is_empty: bool
```

## agent.context.runtime_config

### `RuntimeConfigError`

运行时配置异常。

```python
class RuntimeConfigError(Exception)
```

### `RuntimeConfig`

运行时配置。

```python
class RuntimeConfig:
    def __init__(self) -> None

    # Properties
    context_compaction_threshold: int
    keep_recent_turns: int
```

## agent.context.token_estimator

### `TokenEstimator`

Token 估算器。

```python
class TokenEstimator:
    def estimate(self, messages: list[dict]) -> int
```

## agent.context.summarizer

### `Summarizer`

摘要生成器。

```python
class Summarizer:
    def __init__(self, llm_client: LLMClient) -> None
    def summarize(self, current_summary: str, old_turns: list[dict]) -> str
```

## agent.context.compaction_manager

### `CompactionManager`

压缩管理器。

```python
class CompactionManager:
    def __init__(
        self,
        summarizer: Summarizer,
        token_estimator: TokenEstimator,
        runtime_config: RuntimeConfig,
    ) -> None
    def compactIfNeeded(self, session: Session, context_messages: list[dict]) -> None
```

## agent.sessions.session（更新）

```python
class Session:
    # New properties:
    summary: Summary | None    # getter & setter
    compacted_up_to: int       # getter & setter
```

## agent.context.context_builder（更新）

```python
class ContextBuilder:
    def __init__(self, runtime_config: RuntimeConfig) -> None
    def build(self, session: Session) -> list[dict]
```

输出顺序：System Prompt → Soul → Memory → Summary → Recent Turns（最近 N 个完整 Turn）。

## agent.runtime.chat_service（更新）

```python
class ChatService:
    def __init__(
        self,
        session_manager: SessionManager,
        llm_client: LLMClient,
        context_builder: ContextBuilder,
        compaction_manager: CompactionManager,
    ) -> None
    def send(self, user_text: str) -> str
```

## 配置文件

### `config/runtime.json`

```json
{
    "context_compaction_threshold": 4000,
    "keep_recent_turns": 8
}
```
