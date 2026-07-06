# SJTUClaw Step 4 —— Token-based Context Compaction

> README.md 是唯一需求来源。Step0 ~ Step3 已全部完成并通过验收。本任务仅完成 Context Compaction。**禁止实现 Tool Calling、Gateway、Scheduler 等 Step5 之后内容。**

---

# Goal

随着聊天历史不断增长，Runtime 应自动压缩旧上下文。
压缩后的 Context 应保持：
```
System Prompt
↓
Soul
↓
Memory
↓
Summary
↓
Recent Turns
```
其中：Summary 保存长期历史，Recent Turns 保存最近若干轮完整对话，Conversation 保存完整历史（供压缩使用）。

---

# 全局约束

禁止实现：Tool Registry、Tool Calling、Gateway、Scheduler、Workspace、Approval、Skill。不要提前实现任何未来功能。

---

# 架构原则（必须遵守）

## Rule 1

Conversation 永远保存完整消息历史。Conversation 不负责压缩。Conversation 不负责 Summary。

---

## Rule 2

Summary 只保存长期语义。Summary 可以包含：用户长期偏好、长期事实、长期任务状态、已完成的重要任务、未完成的重要任务。Summary 不得包含：tool_calls、tool_response、Tool JSON、Shell 输出、API Response、文件内容、图片 OCR、大段代码、日志。这些内容绝不能进入 Summary。

---

## Rule 3

Context Window 必须按 Turn 维护，不要按 Message。
Turn 定义：普通聊天：User → Assistant。未来 Tool Calling：User → Assistant(tool_calls) → Tool(Response) → Assistant。整个属于一个 Turn，不能拆开。

---

## Rule 4

Recent Window 保存最近 N 个 Turn。N 从配置文件读取，例如 `{"keep_recent_turns": 8}`。不要硬编码。

---

## Rule 5

Recent Turn 永远保持完整。不得出现 User → Assistant(tool_calls) →（被删除）→ Tool(Response) 这种非法上下文。

---

## Rule 6

压缩依据必须是 Context Token 数。不要依据 Message 数或 Turn 数。
流程：Estimate Context Tokens → Token > Threshold → Compaction。Threshold 来自配置。

---

## Rule 7

Compaction 必须采用增量压缩。
流程：Summary + Old Turns → LLM → New Summary → 删除 Old Turns → 重新估计 Token → 如果仍然超限 → 继续压缩。不要一次压缩全部历史。

---

# 当前工程

已有：Conversation、Session、SessionManager、Memory、ContextBuilder、ChatService。

---

# 本 Step 新增

```
agent/context/
    summary.py
    summarizer.py
    token_estimator.py
    compaction_manager.py
    runtime_config.py
```

---

# ==========================
# Atomic Task 1
# ==========================

## Goal

实现 Summary。
新增：`summary.py`
字段：`content`、`updated_at`
Summary 属于 Session，不要属于 Conversation。

---

## Test

创建 Summary，字段正确。

---

# ==========================
# Atomic Task 2
# ==========================

## Goal

实现 RuntimeConfig。
新增：`runtime_config.py`
读取 `config/runtime.json`，至少包含 `context_compaction_threshold`、`keep_recent_turns`。缺失配置抛出异常，不得使用默认值。

---

## Test

修改配置，重新启动，配置生效。

---

# ==========================
# Atomic Task 3
# ==========================

## Goal

实现 TokenEstimator。
新增：`token_estimator.py`
接口：`estimate(messages) -> int`
要求：不调用 LLM，可近似估计，接口独立，后续可替换 tiktoken。

---

## Test

不同长度 Context，Token 数应递增。

---

# ==========================
# Atomic Task 4
# ==========================

## Goal

实现 Summarizer。
新增：`summarizer.py`
接口：`summarize(current_summary, old_turns) → new_summary`
Summarizer 负责调用 LLM、更新 Summary。不要修改 Session，不要修改 Conversation。

---

Prompt 必须要求模型保留：用户偏好、长期事实、长期目标、当前任务状态。删除：寒暄、重复内容、无意义闲聊。禁止编造事实。

---

## 特殊要求

未来如果收到 `assistant(tool_calls)`、`tool(tool_response)`，必须忽略，不得进入 Summary。

---

## Test

Mock LLM，生成 Summary，确认 Tool Message 未进入 Summary。

---

# ==========================
# Atomic Task 5
# ==========================

## Goal

实现 CompactionManager。
新增：`compaction_manager.py`
负责：Estimate Tokens → 判断是否超限 → 选择需要压缩的 Old Turns → 调用 Summarizer → 更新 Summary → 将这些 Old Turns 标记为“已被摘要替代”并从上下文构建范围中移除（Context Window 中只保留 Summary 作为它们的代表） → 重新估计上下文 Token 数 → 若仍超限则继续压缩下一批 Old Turns。Conversation 内的完整历史消息不做任何物理删除，仅影响发送给 LLM 的上下文。
注意：Conversation 永远保留全部历史消息，即使已经被 Summarizer 压缩过的部分也保留，仅不进入上下文。任何模块（包括 CompactionManager）都不得调用 Conversation 的删除方法。未来如果需要重建 Summary 或调试，必须能依靠 Conversation 中的完整历史重新生成。

---

## Test

构造长上下文，超过 Threshold，能够自动压缩。

---

# ==========================
# Atomic Task 6
# ==========================

## Goal

修改 ContextBuilder。
最终 Context：System Prompt → Soul → Memory → Summary → Recent Turns。Recent Turns 必须保持完整 Turn，不要拆分。
Recent Turns 必须从 Conversation 中取出未被压缩标记的最近 N 个完整 Turn。已被 Summary 覆盖的更早 Turn 不再出现在 messages 列表中。
---

## Test

构造多个 Turn，build() 返回 Summary + Recent Turns，顺序正确。

---

# ==========================
# Atomic Task 7
# ==========================

## Goal

修改 ChatService。
发送请求前调用 CompactionManager。不要自己计算 Token，不要自己更新 Summary，不要自己删除历史。

---

## Test

Mock CompactionManager，确认 ChatService 调用 `compact_if_needed()`。

---

# ==========================
# Atomic Task 8
# ==========================

## Goal

SessionStore 增加 Summary 持久化。退出，重新启动，Summary 保留。

---

## Test

压缩，退出，重新启动，Summary 正常恢复。

---

# ==========================
# Atomic Task 9
# ==========================

## Goal

异常处理。
LLM Summary 失败：Summary 保持旧值，Conversation 不删除，Recent Turns 不删除，下一轮继续尝试。不得丢失任何消息。

---

## Test

Mock LLM 抛异常。Conversation 长度保持不变，Summary 保持旧值。

---

# 最终验收

## Token
✔ 根据 Token 判断压缩
✔ Token 阈值来自配置
✔ TokenEstimator 独立

---

## Summary
✔ Session 持有 Summary
✔ Summary 持久化
✔ Summary 恢复

---

## Recent Turns
✔ 保留最近 N 个 Turn
✔ N 来自配置
✔ Turn 不拆分
✔ Tool Call 与 Tool Response 保持完整链路

---

## Context
最终发送顺序固定：System Prompt → Soul → Memory → Summary → Recent Turns。

---

## Safety
✔ Tool Call 永远不能进入 Summary
✔ Tool Response 永远不能进入 Summary
✔ JSON 不进入 Summary
✔ Shell 输出不进入 Summary
✔ 文件内容不进入 Summary

---

## Error
✔ Summary 失败不丢历史
✔ 可继续聊天

---

## README
确认 Step4 全部完成。不要实现 Step5。

---

# Forbidden

禁止新增：Tool Registry、Tool Calling、Gateway、Scheduler、Workspace、Approval、Skill。全部禁止。

---

完成全部验收后，仅输出：
```
Step4 completed successfully.
```