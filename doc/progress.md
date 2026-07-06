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
