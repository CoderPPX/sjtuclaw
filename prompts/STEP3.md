# SJTUClaw Step 3 —— System Prompt、Soul 与 Memory

> README.md 是唯一需求来源。Step0~Step2 已全部完成。本任务仅完成 Step3。**不要实现 Step4 及之后内容。**

---

# Goal

实现 Stable Context。包括：System Prompt、Soul、Memory、Context Builder。之后所有 LLM 请求都必须经过 Context Builder，不要在 ChatService 中拼接 messages。

---

# 全局约束

禁止实现：Summary、Compaction、Tool、Gateway、Scheduler、Workspace、Approval、Skill。不要提前设计。

---

# 保持已有模块稳定

不要修改 Conversation、Session、SessionStore、SessionManager、LLMClient。
允许修改 ChatService，仅用于接入 Context Builder。

---

# 当前工程

```
agent/
    runtime/
        chat_service.py
    sessions/
        session.py
```

---

# 本 Step 最终新增

```
agent/
    context/
        __init__.py
        context_builder.py
    memory/
        __init__.py
        memory.py
        memory_store.py
config/
    system_prompt.md
    soul.md
```

---

# ==========================
# Atomic Task 1
# ==========================

## Goal

实现 Memory。
新增：`memory.py`
定义：`Memory`
至少包含：`memory_id`、`content`、`created_at`
Memory 只表示长期事实，不要包含 Session，不要包含 Conversation。

---

## Test

创建 Memory，检查字段正确。

---

# ==========================
# Atomic Task 2
# ==========================

## Goal

实现 MemoryStore。
新增：`memory_store.py`
职责：`add()`、`delete()`、`list()`、`load()`、`save()`
建议 `data/memory/` 保存。Memory 跨 Session，不要属于 Session。

---

## Test

新增 Memory，重启，仍存在。

---

# ==========================
# Atomic Task 3
# ==========================

## Goal

System Prompt 改为配置文件。
新增：`config/system_prompt.md`
程序启动读取，不存在提示错误。不要写死字符串。

---

## Test

修改 system_prompt.md，重新启动，能够生效。

---

# ==========================
# Atomic Task 4
# ==========================

## Goal

Soul 新增：`config/soul.md`
程序启动读取，不存在提示错误。不要写死。

---

## Test

修改 Soul，重新启动，回答风格变化。

---

# ==========================
# Atomic Task 5
# ==========================

## Goal

实现 ContextBuilder。
新增：`context_builder.py`
提供：`build(session) → messages`
输出顺序：System Prompt → Soul → Memory → Conversation，全部 messages。不要 Summary，不要 Tool。

---

## Test

Memory 2条，Conversation 3条，最终 messages 顺序正确。

---

# ==========================
# Atomic Task 6
# ==========================

## Goal

改造 ChatService。
以前：Conversation → LLM
现在：Current Session → ContextBuilder → LLM
ChatService 不要知道 System Prompt、Memory、Soul。

---

## Test

Mock ContextBuilder，检查 ChatService 调用 `build()` 而不是自己拼 messages。

---

# ==========================
# Atomic Task 7
# ==========================

## Goal

CLI 增加 Memory 命令。
支持：`/memory add xxx`、`/memory list`、`/memory delete id`
CLI 自己处理，不要发送 LLM。

---

## Test

执行 `/memory list` 不会请求LLM。

---

# ==========================
# Atomic Task 8
# ==========================

## Goal

异常处理。
system_prompt 缺失 → 错误。Soul 缺失 → 错误。Memory 损坏 → 错误。不要静默恢复，不要自动覆盖。

---

## Test

分别删除 system_prompt.md、soul.md，程序提示。

---

# ==========================
# Atomic Task 9
# ==========================

## Goal

代码整理。
依赖关系：main → ChatService → ContextBuilder → SessionManager → MemoryStore → Session → Conversation → LLMClient
ContextBuilder 不知道 CLI。Memory 不知道 Session。

---

# 最终验收

## Stable Context
✔ System Prompt
✔ Soul
✔ Memory
全部进入 LLM。

---

## Memory
✔ add
✔ list
✔ delete
✔ 重启恢复
✔ 跨 Session

---

## Prompt
✔ system_prompt配置
✔ soul配置
✔ 修改配置立即生效

---

## ContextBuilder
✔ 唯一负责 messages拼接
✔ ChatService 不拼messages

---

## CLI
✔ memory命令 CLI处理

---

## README
确认 Step3 全部完成。不要实现 Step4。

---

# Forbidden

禁止新增：Summary、Compaction、Tool Registry、Tool Calling、Gateway、Scheduler、Workspace、Approval、Skill。全部禁止。

---

完成全部验收后，仅输出：
```
Step3 completed successfully.
```