# SJTUClaw Architecture —— Step 2

## 概述

Step 2 在 Step 1 的基础上实现了多 Session 管理与 JSON 持久化。程序启动时自动恢复所有 session，支持多 session 切换隔离。

## 新增模块

```
agent/sessions/
├── session.py            # Session 数据结构
├── session_store.py      # JSON 持久化
├── session_manager.py    # Session 管理
```

## 模块职责

### Session

- 包含 `session_id`、`title`、`conversation`、`created_at`、`updated_at`
- `conversation = Conversation`，不对 Conversation 做包装
- 不负责 JSON 读写、切换、LLM、CLI

### SessionStore

- 负责 JSON 读写
- `save()`、`load()`、`delete()`、`list()`
- 一个 session 一个 JSON 文件 (`data/sessions/<id>.json`)
- 不管理当前 session，不调用 LLM

### SessionManager

- `new()`、`switch()`、`list()`、`rename()`、`delete()`、`current()`
- 内部维护 `current_session` 和 `_sessions` 字典
- 启动时自动加载磁盘 session，为空自动创建默认 session
- 所有 JSON 操作委托给 SessionStore

### ChatService（修改）

- 通过 SessionManager 获取当前 session 的 conversation
- 所有聊天进入当前 session
- 调用 `session.touch()` 更新时间戳

## 依赖关系

```
main → ChatService → SessionManager → SessionStore → Session → Conversation → LLMClient
```

- Conversation 不知道 Session
- Session 不知道 LLM
- Store 不知道 CLI
