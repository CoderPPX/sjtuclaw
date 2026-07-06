# SJTUClaw 开发进度

## Bootstrap (Task 0) —— 项目初始化

**完成时间**: 2026-07-06

### 所做工作

- 初始化 Git 仓库（`git init`）
- 创建 `.gitignore`，忽略 `__pycache__/`、`*.pyc`、IDE 配置、`node_modules/`、`dist/`、`build/`、`*.db`、`data/`、`logs/`，以及 `config/*` 但保留 `.gitkeep` 和 `*.example.json`
- 创建 `requirements.txt`，包含所有基础依赖：pydantic, pydantic-settings, httpx, openai, anthropic, textual, rich, fastapi, uvicorn, SQLAlchemy, loguru, APScheduler, PyQt6
- 执行 `pip install -r requirements.txt`，所有依赖安装成功
- 创建 `config/.gitkeep`（确保 config 目录被 Git 跟踪）
- 创建 `config/models.example.json` 作为配置模板，所有 api_key 均为空字符串
- 创建完整工程目录结构：agent/（含 runtime, providers, context, sessions, memory, tools, scheduler, workspace, approval, skills）、gateway/、cli/、desktop/、frontend/、tests/、scripts/、data/（含 attachments, downloads, workspace）、logs/、docs/
- 所有 Python 包目录均创建空的 `__init__.py`

### 新增文件

- `.gitignore`
- `requirements.txt`
- `config/.gitkeep`
- `config/models.example.json`
- `agent/__init__.py`
- `agent/runtime/__init__.py`
- `agent/providers/__init__.py`
- `agent/context/__init__.py`
- `agent/sessions/__init__.py`
- `agent/memory/__init__.py`
- `agent/tools/__init__.py`
- `agent/scheduler/__init__.py`
- `agent/workspace/__init__.py`
- `agent/approval/__init__.py`
- `agent/skills/__init__.py`
- `gateway/__init__.py`
- `cli/__init__.py`
- `desktop/__init__.py`
- `tests/__init__.py`
- `scripts/__init__.py`

### 注意事项

- 未修改 README.md
- 未实现任何 Runtime 或业务逻辑
- 未写入任何真实 API Key
- config/ 下所有具体配置文件（models.json, system_prompt.md, soul.md）由 .gitignore 忽略，需用户自行创建

## Step 0 —— LLM API 接入

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/providers/model_config.py`：使用 Pydantic 定义 `ModelConfig`，包含 `type`（openai/anthropic）、`base_url`、`api_key`、`model` 字段，字段缺失通过 Pydantic 验证
- 创建 `agent/providers/model_loader.py`：实现 `loadModel()` 函数，读取 `config/models.json`，返回 `ModelConfig`。检查文件存在性、JSON 格式、default 键、模型键、必填字段完整性。全部缺失抛出 `ModelLoadError`
- 创建 `agent/providers/llm_client.py`：实现 `LLMClient`，根据 `ModelConfig.type` 初始化 OpenAI 或 Anthropic 客户端，提供统一 `chat(messages) -> str` 接口。错误处理覆盖 API 失败、HTTP 失败、空响应等情况，抛出 `LLMError`
- 创建 `main.py`：程序入口，读取配置 → 初始化 Client → 构造 messages → 调用 LLM → 输出 `Assistant:` 回复。所有错误打印到 stderr 并以非 0 退出码退出。messages 固定为 `"你好，请介绍一下自己。"`

### 新增文件

- `agent/providers/model_config.py`
- `agent/providers/model_loader.py`
- `agent/providers/llm_client.py`
- `main.py`

### 验证结果

- `ModelConfig` 正常构造，非法 type 被拒绝
- `ModelLoader` 文件缺失、default 缺失、模型缺失、字段缺失均抛出明确异常
- `LLMClient` 可正常初始化（实际 API 调用需用户填入 API Key）
- `main.py` 在无网络时输出 `LLM request failed: Connection error.`

### 注意事项

- 未实现：多轮对话、Session、Memory、Tool、Gateway、Scheduler 等后续 Step 功能
- 各模块严格单一职责：model_config 不知道文件格式，model_loader 不知道 LLM，llm_client 不知道配置位置
- 无循环依赖：provider 不引用 main
