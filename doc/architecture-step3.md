# SJTUClaw Architecture —— Step 3

## 概述

Step 3 实现了 Stable Context，包括 System Prompt、Soul、Memory、Context Builder。所有 LLM 请求都经过 ContextBuilder，不再在 ChatService 中拼接 messages。

## 新增模块

```
agent/context/
    context_builder.py    # 上下文构建器
agent/memory/
    memory.py             # Memory 数据结构
    memory_store.py       # Memory 持久化
config/
    system_prompt.md      # 系统提示词
    soul.md               # Agent 人格定义
```

## 模块职责

### Memory

- 表示长期事实，包含 `memory_id`、`content`、`created_at`
- 跨 Session 共享，不属于某个 Session
- 纯数据结构，不负责持久化

### MemoryStore

- `add()`、`delete()`、`list()`、`load()`、`save()`
- JSON 持久化到 `data/memory/`，每个 memory 一个文件
- 跨 Session 共享，所有 Session 均可访问

### ContextBuilder

- `build(session) -> messages`
- 输出顺序：System Prompt → Soul → Memory → Conversation
- 读取 `config/system_prompt.md` 和 `config/soul.md`
- 不知道 CLI、LLM、Session 内部细节

### ChatService（修改）

- 通过 ContextBuilder 构建上下文
- 不知道 System Prompt、Memory、Soul 的具体内容

## 依赖关系

```
main → ChatService → ContextBuilder → SessionManager → MemoryStore → Session → Conversation → LLMClient
```

- ContextBuilder 不知道 CLI
- Memory 不知道 Session
- ChatService 不直接拼接 messages
