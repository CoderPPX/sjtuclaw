# SJTUClaw Architecture —— Step 4

## 概述

Step 4 实现了 Token-based Context Compaction（基于 token 数的上下文压缩）。随着聊天历史增长，Runtime 自动压缩旧上下文，保留 System Prompt → Soul → Memory → Summary → Recent Turns 的结构。

## 架构原则

### Rule 1
Conversation 永远保存完整历史，不负责压缩、不负责 Summary。

### Rule 2
Summary 只保存长期语义（偏好、事实、任务状态），不包含 tool_calls、tool_results、JSON、Shell 输出等。

### Rule 3-5
Context Window 按 Turn 维护，Recent Window 保存最近 N 个完整 Turn，不得拆分 Turn。

### Rule 6-7
压缩依据是 Context Token 数（非消息数）。采用增量压缩：一次压缩一部分 Old Turns，迭代直到低于阈值。

## 新增模块

```
agent/context/
├── summary.py              # Summary 数据结构
├── runtime_config.py        # 运行时配置加载
├── token_estimator.py       # Token 估算
├── summarizer.py            # LLM 摘要生成
├── compaction_manager.py    # 压缩管理器
```

## 模块职责

### Summary
- 字段：`content`、`updated_at`
- 属于 Session，不属于 Conversation
- is_empty 属性判断是否有内容

### RuntimeConfig
- 读取 `config/runtime.json`
- 字段：`context_compaction_threshold`、`keep_recent_turns`
- 缺失配置抛出 RuntimeConfigError

### TokenEstimator
- `estimate(messages) -> int`
- 近似估算，不调用 LLM
- CJK 字符权重为 2，ASCII 为 1
- 后续可替换为 tiktoken

### Summarizer
- `summarize(current_summary, old_turns) -> new_summary`
- 调用 LLM 生成摘要
- 忽略 tool_calls、tool_results

### CompactionManager
- `compactIfNeeded(session, context_messages)`
- 流程：估算 Token → 超限？→ 选择 Old Turns → Summarizer → 更新 Summary → 标记 compacted_up_to → 重新估算
- 不删除任何消息

## Context 顺序（最终）

```
System Prompt → Soul → Memory → Summary → Recent Turns
```

## 依赖关系

```
ChatService → CompactionManager → Summarizer → LLMClient
ChatService → ContextBuilder → RuntimeConfig
ContextBuilder 使用 Summary + Recent Turns
Session 持有 Summary
SessionStore 持久化 Summary
```
