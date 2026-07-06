# SJTUClaw Step 2 —— 多 Session 与持久化

> README.md 是唯一需求来源。
> Step0、Step1 已全部完成并通过验收。
> 本任务仅完成 Step2。
> **不要实现 Step3 及之后任何功能。**

---

# Goal

在 Step1 单一 Conversation 的基础上，实现：多 Session、Session 管理、Session 持久化、CLI Session 命令。程序重启后能够恢复所有 Session。
**本 Step 不实现 Context Builder。**
不要实现：Memory、Soul、System Prompt、Compaction、Tool。

---

# 全局约束

禁止实现：Context Builder、Memory、Soul、Tool Calling、Gateway、Scheduler、Workspace、Approval、Skill、Compaction。不要提前设计这些模块。

---

# 保持已有模块稳定

不要修改 Conversation、ChatService、LLMClient，只能扩展。

---

# 当前工程

```
agent/
    runtime/
        conversation.py
        chat_service.py
```

---

# 本 Step 最终新增

```
agent/
    sessions/
        __init__.py
        session.py
        session_store.py
        session_manager.py
    runtime/
        chat_service.py   (允许修改)
main.py
```

---

# ==========================
# Atomic Task 1
# ==========================

## Goal

实现 Session。
新增：`session.py`
定义：`Session`
包含：`session_id`、`title`、`conversation`、`created_at`、`updated_at`
其中 `conversation = Conversation`，不要把 messages 放进 Session，Conversation 继续负责 messages。

---

## Requirements

Session 不负责：保存文件、切换、读取JSON、LLM、CLI。

---

## Test

创建 Session，检查 `session_id`、`title`、`conversation`、`created_at`、`updated_at` 全部存在。

---

# ==========================
# Atomic Task 2
# ==========================

## Goal

实现 SessionStore。
新增：`session_store.py`
职责：仅负责 JSON 读写。
建议：`data/sessions/`，一份 Session 一个 JSON，不要所有 Session 写进一个文件。

---

提供：`save()`、`load()`、`delete()`、`list()`

---

不要：管理当前 Session，不要调用 LLM。

---

## Test

创建 Session，保存，关闭程序，重新读取，内容一致。

---

# ==========================
# Atomic Task 3
# ==========================

## Goal

实现 SessionManager。
新增：`session_manager.py`
负责：`new()`、`switch()`、`list()`、`rename()`、`delete()`、`current()`
内部维护 `current_session`。

---

不要直接操作 JSON，全部调用 SessionStore。

---

## Test

创建三个 Session，切换，删除。检查当前 Session 正确。

---

# ==========================
# Atomic Task 4
# ==========================

## Goal

改造 ChatService。
以前：Conversation
现在：SessionManager → Current Session → Conversation
所有聊天都进入当前 Session。

---

不要自己维护 Conversation。

---

## Test

创建 Session A，聊天。切换 Session B，聊天。检查两个历史不同。

---

# ==========================
# Atomic Task 5
# ==========================

## Goal

CLI 增加 Session 命令。
支持：`/session new`、`/session list`、`/session switch <id>`、`/session rename <id> <title>`、`/session delete <id>`
全部 CLI 自己解析，不要发送给 LLM。

---

## Test

执行 `/session list` 不会请求LLM。执行 `/session new` 不会请求LLM。

---

# ==========================
# Atomic Task 6
# ==========================

## Goal

程序启动恢复 Session。
启动 `python main.py`，自动读取 `data/sessions/`。如果为空，自动创建默认 Session。
退出后重新启动，历史仍存在。

---

## Test

第一次聊天，退出。第二次重新启动，查看 Session，消息仍存在。

---

# ==========================
# Atomic Task 7
# ==========================

## Goal

异常处理。
JSON损坏：提示 `Invalid session file.`，不要删除文件，不要静默覆盖。
保存失败：打印错误，继续运行。

---

## Test

手动修改JSON，程序启动，能够提示错误，其它Session正常。

---

# ==========================
# Atomic Task 8
# ==========================

## Goal

代码整理。
依赖关系：main → ChatService → SessionManager → SessionStore → Session → Conversation → LLMClient
Conversation 不知道 Session。Session 不知道 LLM。Store 不知道 CLI。

---

# 最终验收

## Session
✔ 多 Session
✔ Session 独立
✔ 标题
✔ 更新时间
✔ 创建时间

---

## Persistence
✔ JSON
✔ 重启恢复
✔ 一Session一文件
✔ 保存失败提示

---

## CLI
✔ new
✔ list
✔ switch
✔ rename
✔ delete
全部 CLI处理。

---

## Chat
✔ 当前 Session 聊天
✔ 切换后历史隔离
✔ LLM收到当前 Session 历史

---

## Code
✔ Session 不负责 JSON
✔ Store 不负责切换
✔ Manager 不负责 LLM
✔ Conversation 保持独立

---

## README
确认 Step2 全部完成。不要实现 Step3。

---

# Forbidden

禁止新增：Context Builder、Memory、Soul、Prompt Loader、Tool、Gateway、Scheduler、Workspace、Approval、Skill、Compaction。全部禁止。

---

完成全部验收后，仅输出：
```
Step2 completed successfully.
```