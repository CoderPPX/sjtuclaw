# SJTUClaw Step 0 —— LLM API 接入

> 本任务必须严格遵循 README.md。README.md 是唯一需求来源。**不要实现 Step1 及之后的任何功能。**当前仅完成 Step0。

---

# Goal

完成一个最小可运行的 LLM API 调用程序。
程序启动后：1. 读取配置 2. 检查配置是否合法 3. 构造一条 user message 4. 调用 LLM 5. 输出 assistant 回复 6. 正确处理各种错误
除此之外，不实现任何 Runtime 功能。

---

# 全局约束（必须遵守）

## 1. 不允许提前实现后续 Step

禁止实现：多轮对话、Session、Memory、Soul、System Prompt 文件、Tool Calling、Gateway、Scheduler、Workspace、Approval、Skill、GUI、Compaction。如果发现自己写了这些代码，请删除。

---

## 2. 不允许修改 README

README.md 是课程规范。不得修改。

---

## 3. 保持模块职责单一

一个模块只负责一件事情。不要把所有代码写进 main.py。

---

## 4. 所有代码必须具有类型注解。

---

## 5. 不允许硬编码 API Key。

---

# 当前假设

Bootstrap 已完成。
目录如下：
```
agent/
    providers/
config/
tests/
```
requirements 已安装。config/models.example.json 已存在。config/models.json 由用户自行创建。

---

# 最终目录

本 Step 最终允许新增：
```
agent/
    providers/
        __init__.py
        model_config.py
        model_loader.py
        llm_client.py
main.py
```
除此之外不要新增业务模块。

---

# ==========================
# Atomic Task 1
# ==========================

## Goal

实现模型配置的数据结构。

## Requirements

新增：`agent/providers/model_config.py`
定义：`ModelConfig`
至少包含：type、base_url、api_key、model
使用 Pydantic。不要包含业务逻辑。不要读取文件。不要请求网络。不要打印任何内容。

---

## Test

编写一个临时测试：`ModelConfig(...)` 能够正常构造。删除测试代码。

---

# ==========================
# Atomic Task 2
# ==========================

## Goal

实现 models.json 加载器。
新增：`agent/providers/model_loader.py`
职责：仅负责读取 `config/models.json`，解析 `{"default": "...", "models": {...}}`，返回 `ModelConfig`。

---

## 必须检查

models.json 不存在 → 抛出明确异常。
default 不存在 → 抛出异常。
模型不存在 → 抛出异常。
字段缺失 → 抛出异常。

---

## 不允许

不要请求网络。不要初始化 OpenAI。不要打印。

---

## Test

分别测试：

### Case1
models.json 正常。应成功返回。

---

### Case2
文件不存在。应提示：`config/models.json not found`

---

### Case3
default 配置错误。应提示：`default model xxx not found`

---

# ==========================
# Atomic Task 3
# ==========================

## Goal

实现统一 LLM Client。
新增：`agent/providers/llm_client.py`
定义：`LLMClient`
职责：根据 `ModelConfig.type` 初始化 OpenAI 或者 Anthropic，不得支持其他类型。

---

提供统一接口：`chat(messages) -> str`
输入：`list[dict]`，输出：assistant文本。

---

## 错误处理

API失败 → 抛异常。HTTP失败 → 抛异常。响应为空 → 抛异常。不要打印。

---

## 不允许

不要维护历史。不要保存messages。不要实现stream。不要实现tool。

---

## Test

使用 `[{"role":"user","content":"hello"}]` 能够返回字符串。

---

# ==========================
# Atomic Task 4
# ==========================

## Goal

实现 main.py。
职责：仅：读取配置 → 初始化Client → 构造 messages → 请求LLM → 输出结果

---

messages 固定：`你好，请介绍一下自己。` 不要读取stdin。不要循环。

---

程序入口：`python main.py`

---

## 错误处理

配置不存在 → 打印错误。API失败 → 打印错误。网络失败 → 打印错误。程序退出码非0。

---

## Test

运行 `python main.py`，看到 `Assistant: xxxx`

---

# ==========================
# Atomic Task 5
# ==========================

## Goal

代码整理。
要求：provider 不知道 main。main 不知道配置格式。loader 不知道 OpenAI。client 不知道文件位置。模块之间只能通过接口通信。不要循环依赖。

---

# 最终验收

完成后逐项检查：

## 工程结构
✔ model_config.py
✔ model_loader.py
✔ llm_client.py
✔ main.py

---

## 功能
✔ 能读取 models.json
✔ 能加载默认模型
✔ 能请求 OpenAI
✔ 能请求 Anthropic
✔ 能输出 assistant 回复

---

## 错误处理
✔ models.json 缺失
✔ default 缺失
✔ API Key 缺失
✔ 网络失败
✔ HTTP错误
✔ 空响应
都有明确提示。

---

## 代码质量
✔ 类型注解完整
✔ 无循环依赖
✔ 每个模块职责单一
✔ 不超过约200行/文件（建议）
✔ 无重复代码

---

## README 对照

确认 Step0 所有要求均已满足。不要实现任何 Step1 内容。

---

# Forbidden

禁止新增：Session、Context Builder、Memory、Soul、Tool、Runtime、CLI Loop、Gateway、Scheduler、Workspace、Approval、Skill、GUI、Compaction。如果实现了，请删除。

---

完成所有验收后，仅输出：
```
Step0 completed successfully.
```