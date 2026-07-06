# SJTUClaw API Reference —— Step 0

## agent.providers.model_config

### `ModelConfig`

Pydantic 模型，定义 LLM 模型配置。

```python
class ModelConfig(BaseModel):
    type: str        # "openai" | "anthropic"
    base_url: str    # API 基础 URL
    api_key: str     # API 密钥
    model: str       # 模型名称
```

## agent.providers.model_loader

### `ModelLoadError`

配置加载错误异常。

```python
class ModelLoadError(Exception)
```

### `loadModel(name: str | None = None) -> ModelConfig`

加载模型配置。

- 参数 `name`：模型 key，为 None 时加载 default 模型
- 返回：`ModelConfig` 实例
- 抛出 `ModelLoadError`：文件不存在、JSON 格式错误、default 缺失、模型缺失、字段缺失

## agent.providers.llm_client

### `LLMError`

LLM API 调用错误异常。

```python
class LLMError(Exception)
```

### `LLMClient`

统一 LLM 客户端。

```python
class LLMClient:
    def __init__(self, config: ModelConfig) -> None
    def chat(self, messages: list[dict]) -> str
```

- `__init__`：根据 `ModelConfig.type` 初始化 OpenAI 或 Anthropic 客户端
- `chat(messages)`：发送聊天请求，返回 assistant 文本字符串
- 抛出 `LLMError`：API 失败、HTTP 失败、空响应

## main.py

```python
def main() -> None
```

- 读取默认配置 → 初始化 LLMClient → 构造 `[{"role": "user", "content": "你好，请介绍一下自己。"}]` → 调用 chat() → 打印 `Assistant: <回复>`
- 所有错误打印到 stderr，退出码 1
