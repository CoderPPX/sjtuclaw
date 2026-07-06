# SJTUClaw Bootstrap（Task 0）

你正在实现 **SJTUClaw**，一个完全自主实现的 AI Agent Runtime。整个项目必须**严格按照 README.md 的要求实现**。README.md 是最高优先级规范，任何设计、目录结构、接口和实现都必须遵循 README，不允许自行修改需求，不允许提前实现后续 Step。本任务仅完成 **Project Bootstrap**，不要实现任何 Runtime 或业务逻辑。

---

# 本任务目标

仅完成以下内容：Git 初始化、工程目录初始化、requirements.txt、.gitignore、config 初始化、安装依赖。不要实现任何 Agent Runtime。

---

# Git 初始化

如果当前目录不是 Git 仓库：
```bash
git init
git add .
git commit -m "Initial project bootstrap"
```
如果已经是 Git 仓库，则不要重新初始化。**不要修改 README.md。**

---

# 配置管理（重要）

本项目统一使用 `config/models.json` 管理所有 LLM 配置。models.json 应支持配置多个模型，每个模型至少包含：type（仅支持 openai 或 anthropic）、base_url、api_key、model。例如（仅示意，禁止填写真实 Key）：
```json
{
  "default": "gpt-4.1",
  "models": {
    "gpt-4.1": {
      "type": "openai",
      "base_url": "https://api.openai.com/v1",
      "api_key": "",
      "model": "gpt-4.1"
    },
    "claude-sonnet": {
      "type": "anthropic",
      "base_url": "https://api.anthropic.com",
      "api_key": "",
      "model": "claude-sonnet-4"
    }
  }
}
```
这里只创建模板文件。所有 api_key 必须为空字符串。禁止写入任何真实 API Key。

---

# Git 安全要求

由于 config/ 下将保存用户配置，因此：**config 文件夹必须提交到 Git。**但是：**config 下所有具体配置文件必须忽略。**例如：
```
config/*
!config/.gitkeep
```
因此创建 `config/.gitkeep`。不要提交 `config/models.json`、`config/system_prompt.md`、`config/soul.md`，这些文件应由用户自行创建或复制。如果需要模板，可创建 `config/models.example.json` 作为示例配置，并确保其中不包含任何真实 API Key。

---

# .gitignore

创建（或补充）`.gitignore`。至少包含：
```gitignore
__pycache__/
*.pyc

.vscode/
.idea/

node_modules/
dist/
build/

*.db

data/
logs/

config/*
!config/.gitkeep
!config/*.example.json
```
不要忽略 `config/` 目录本身。

---

# requirements.txt

创建 requirements.txt。仅添加当前阶段需要的基础依赖：
```
pydantic
pydantic-settings
httpx

openai
anthropic

textual
rich

fastapi
uvicorn

SQLAlchemy

loguru

APScheduler

PyQt6
```
不要添加 LangChain、LlamaIndex、AutoGen、CrewAI、Haystack、Semantic Kernel、任何 Agent Framework。整个 Runtime 必须自行实现。

---

# 安装依赖

生成 requirements.txt 后执行 `pip install -r requirements.txt`。不要创建虚拟环境、使用 conda、使用 poetry、使用 uv，默认直接使用系统 Python。

---

# 工程目录

创建如下目录：
```
agent/
    runtime/
    providers/
    context/
    sessions/
    memory/
    tools/
    scheduler/
    workspace/
    approval/
    skills/

gateway/

cli/

desktop/

frontend/

tests/

scripts/

config/

data/
    attachments/
    downloads/
    workspace/

logs/

docs/
```
如果目录已经存在，不要覆盖。

---

# Python 包初始化

所有 Python 包目录创建 `__init__.py`，文件保持为空。frontend、docs、logs、data 无需创建 `__init__.py`。

---

# 本任务禁止事项

不要实现 Runtime、Provider、Session、Context Builder、Memory、Tool Registry、Agent Loop、CLI、Gateway、Scheduler、Workspace、Approval、Skill、GUI。不要生成任何业务代码。Bootstrap 完成即可。

---

# 验收标准

结束前确认：Git 已初始化（若原本不是 Git 仓库）、README.md 未修改、requirements.txt 已创建、pip install 成功、.gitignore 配置正确、config/.gitkeep 已创建、config/models.example.json 已创建、所有目录创建完成、Python 包均包含空的 __init__.py、未提交任何 API Key、未实现任何 Runtime 或业务代码。全部满足后输出：
```
Bootstrap completed successfully.
```