# SJTUClaw API Reference —— Bootstrap

Bootstrap 阶段尚未实现任何公开 API。以下为项目基础设施的配置文件说明。

## 配置文件

### `config/models.example.json`

模板文件，用户需复制为 `config/models.json` 并填入实际配置。

```json
{
  "default": "gpt-4.1",
  "models": {
    "<model-key>": {
      "type": "openai | anthropic",
      "base_url": "<API base URL>",
      "api_key": "<API key>",
      "model": "<model name>"
    }
  }
}
```

- `default` (str)：默认使用的模型 key
- `models` (dict)：模型配置字典，key 为模型别名
- `type` (str)：Provider 类型，仅支持 `"openai"` 或 `"anthropic"`
- `base_url` (str)：API 基础 URL
- `api_key` (str)：API 密钥
- `model` (str)：模型名称

### `config/runtime.json`（Step4 引入）

```json
{
  "context_compaction_threshold": <int>,
  "keep_recent_turns": <int>,
  "max_tool_iterations": <int>
}
```

### `config/system_prompt.md`（Step3 引入）

Markdown 格式的系统提示词文件。

### `config/soul.md`（Step3 引入）

Markdown 格式的 Agent 人格定义文件。
