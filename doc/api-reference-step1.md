# SJTUClaw API Reference —— Step 1

## agent.runtime.conversation

### `Conversation`

对话历史管理器。

```python
class Conversation:
    def __init__(self) -> None
    def appendUser(self, text: str) -> None
    def appendAssistant(self, text: str) -> None
    def messages(self) -> list[dict]
    def clear(self) -> None
```

- `appendUser(text)`: 追加用户消息（role: "user"）
- `appendAssistant(text)`: 追加助手消息（role: "assistant"）
- `messages()`: 返回完整消息列表的副本
- `clear()`: 清空所有消息

## agent.runtime.chat_service

### `ChatService`

对话协调服务。

```python
class ChatService:
    def __init__(self, conversation: Conversation, llm_client: LLMClient) -> None
    def send(self, user_text: str) -> str
```

- `__init__(conversation, llm_client)`: 需要 Conversation 和 LLMClient 实例
- `send(user_text)`: 发送用户消息，返回助手回复
  - 流程：appendUser → LLM.chat(全部历史) → appendAssistant → 返回
  - 失败时用户消息保留，不追加空 assistant
  - 抛出 LLMError

## Main.py

```python
def main() -> None
```

- CLI 循环
- 输入格式：`User> <message>`
- 输出格式：`Assistant> <reply>`
- 命令：`/exit` → 打印 `bye.`，退出码 0
- 错误时打印 `LLM request failed: <reason>`，继续循环
