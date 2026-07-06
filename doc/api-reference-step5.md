# SJTUClaw API Reference —— Step 5

## Runtime Message Protocol

### `BaseMessage`
```python
class BaseMessage:
    role: str
    content: str
    timestamp: datetime
    def toDict(self) -> dict
    @classmethod def fromDict(cls, data: dict) -> BaseMessage
```

### `UserMessage`, `AssistantMessage`, `SystemMessage`
```python
class UserMessage(BaseMessage): ...
class AssistantMessage(BaseMessage): ...
class SystemMessage(BaseMessage): ...
```

### `ToolCallMessage`
```python
class ToolCallMessage(BaseMessage):
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
```

### `ToolResultMessage`
```python
class ToolResultMessage(BaseMessage):
    tool_call_id: str
    tool_name: str
    result: str
    is_error: bool
```

## Tool Protocol

### `ToolDefinition`
```python
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]
```

### `ToolCall`
```python
class ToolCall:
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
```

### `ToolResult`
```python
class ToolResult:
    tool_call_id: str
    tool_name: str
    result: str
    is_error: bool
```

### `Tool` (abstract)
```python
class Tool(ABC):
    @property @abstractmethod
    def definition(self) -> ToolDefinition: ...
    @abstractmethod
    def execute(self, tool_call: ToolCall) -> ToolResult: ...
```

### `ToolRegistry`
```python
class ToolRegistry:
    def register(self, tool: Tool) -> None
    def unregister(self, name: str) -> None
    def get(self, name: str) -> Tool | None
    def listAll(self) -> list[Tool]
    def definitions(self) -> list[ToolDefinition]
```

### `ToolExecutor`
```python
class ToolExecutor:
    def __init__(self, tool_registry: ToolRegistry) -> None
    def execute(self, tool_call: ToolCall) -> ToolResult
```

## Provider Adapter

### `ProviderAdapter` (abstract)
```python
class ProviderAdapter(ABC):
    @abstractmethod
    def buildRequest(self, messages: list[BaseMessage], tool_definitions: list[ToolDefinition] | None) -> dict
    @abstractmethod
    def parseResponse(self, response: Any) -> ChatResponse
```

### `OpenAIAdapter`, `AnthropicAdapter`
```python
class OpenAIAdapter(ProviderAdapter): ...
class AnthropicAdapter(ProviderAdapter): ...
```

## Agent Runtime

### `ChatResponse`
```python
@dataclass
class ChatResponse:
    assistant_message: str
    tool_calls: list[ToolCall]
    stop_reason: str  # end_turn, stop, max_tokens, tool_use
```

### `AgentRuntime`
```python
class AgentRuntime:
    def __init__(self, session_manager, llm_client, context_builder, compaction_manager,
                 tool_registry, tool_executor, runtime_config) -> None
    def run(self, session_id: str, user_message: str) -> str
```

## LLMClient (updated)
```python
class LLMClient:
    def chat(self, messages: list[BaseMessage], tool_definitions: list[ToolDefinition] | None = None) -> ChatResponse
    def chatDict(self, messages: list[dict]) -> str  # deprecated
```

## Conversation (updated)
```python
class Conversation:
    def appendUser(self, text: str) -> None          # deprecated
    def appendAssistant(self, text: str) -> None      # deprecated
    def messages(self) -> list[dict]                  # deprecated
    def addMessage(self, message: BaseMessage) -> None
    def getMessages(self) -> list[BaseMessage]
    def clear(self) -> None
```

## CLI 新增命令

| 命令 | 说明 |
|------|------|
| `/tools` | 列出所有已注册的工具及其描述 |
