# SJTUClaw Architecture —— Step 0

## 概述

Step 0 实现了最小 LLM API 调用能力。程序启动后读取配置、验证合法性、构造 user message、调用 LLM、输出 assistant 回复。

## 新增模块

```
agent/providers/
├── model_config.py    # ModelConfig Pydantic 模型
├── model_loader.py    # models.json 加载器
├── llm_client.py      # 统一 LLM Client
```

## 模块职责

### model_config.py

- 定义 `ModelConfig`：Pydantic BaseModel，包含 `type`、`base_url`、`api_key`、`model`
- `type` 字段通过 regex 约束仅支持 `openai` 或 `anthropic`
- 纯数据结构，不含业务逻辑，不读取文件，不请求网络

### model_loader.py

- 提供 `loadModel(name: str | None) -> ModelConfig`
- 读取 `config/models.json`，解析 default 和 models 字典
- 检查：文件存在性 → JSON 合法性 → default 存在 → 模型存在 → 字段完整
- 不请求网络，不初始化 LLM

### llm_client.py

- 定义 `LLMClient` 和 `LLMError`
- 根据 `ModelConfig.type` 初始化 OpenAI 或 Anthropic SDK
- 提供统一接口 `chat(messages: list[dict]) -> str`
- 错误处理：API 失败、HTTP 失败、空响应 → 抛出 LLMError

### main.py

- 程序入口：读取配置 → 初始化 Client → 构造 messages → 请求 LLM → 输出结果
- messages 固定为 `"你好，请介绍一下自己。"`
- 所有错误打印到 stderr，退出码非 0

## 依赖关系

```
main.py → model_loader.py → model_config.py
main.py → llm_client.py → model_config.py
```

- model_config 不知道文件位置
- model_loader 不知道 LLM 细节
- llm_client 不知道配置格式
- main 不知道内部实现细节
