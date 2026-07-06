# STEP5.md

# SJTUClaw Step 5 —— Provider-Agnostic Tool Calling Runtime

> README.md 是唯一需求来源。Step0~Step4 已全部完成并通过验收。本任务仅完成：Runtime Message Protocol、Tool Protocol、Provider Adapter、Agent Loop。**不要实现 Gateway、Scheduler、Workspace、Approval、Skill 等 Step6+ 内容。**

---

# Goal

实现一个 Provider 无关的 Agent Runtime。Runtime 不依赖 OpenAI、Anthropic、Gemini、Qwen。所有 Provider 都必须通过 Adapter 接入。Runtime 永远只处理 Internal Messages → Internal Tool Calls → Internal Tool Results，不要让 Runtime 感知 Provider 的消息格式。

---

# 总体架构

```
User → ChatService → AgentRuntime → CompactionManager → ContextBuilder → ProviderAdapter → LLM → ProviderAdapter → Internal Response → ToolExecutor（如果需要）→ ProviderAdapter → LLM → Final Assistant
```

---

# 全局约束

禁止实现：Gateway、Scheduler、Workspace、Approval、Skill、GUI。

---

# Runtime Message Protocol

新增：`agent/runtime/messages.py`
定义统一消息协议。至少包含：`BaseMessage`、`UserMessage`、`AssistantMessage`、`ToolCallMessage`、`ToolResultMessage`、`SystemMessage`。Conversation 中只能保存这些 Message，不要保存 OpenAI Message，不要保存 Anthropic Message。

## Conversation 升级指南

Conversation 的内部存储结构必须从原来的简单数据结构升级为 Protocol Message 对象列表。
为保持 Step 0~4 的接口兼容性，原有的 append_user(text)、append_assistant(text) 方法保留但标记为 deprecated，其内部实现将文本包装为 UserMessage / AssistantMessage。
新增方法：add_message(message: BaseMessage)、get_messages() -> list[BaseMessage]。
Step 5 及之后的所有新代码必须使用新接口，旧接口仅用于兼容遗留测试。
会话持久化（JSON 存储）必须能序列化/反序列化这些 Protocol Message 对象，旧的纯文本记录应能平滑迁移（如自动转换）。



---

## Message 要求

所有 Message 必须具有统一字段：`role`、`content`、`timestamp`。ToolCallMessage 增加：`tool_call_id`、`tool_name`、`arguments`。ToolResultMessage 增加：`tool_call_id`、`tool_name`、`result`、`is_error`。Conversation 永远保存 Protocol Message。

---

# Tool Protocol

新增：`agent/tools/tool_definition.py`、`tool_call.py`、`tool_result.py`
定义：`ToolDefinition`、`ToolCall`、`ToolResult`。Runtime 永远使用这些对象，不要直接使用 Provider Tool JSON。

---

# Tool

新增：`tool.py`
抽象：`Tool`，至少：`definition`、`execute()`。不要返回 OpenAI 格式。

---

# Tool Registry

新增：`tool_registry.py`
职责：`register()`、`unregister()`、`get()`、`list()`、`definitions()`。definitions() 返回 `ToolDefinition`，不要 Provider JSON。

---

# Tool Executor

新增：`tool_executor.py`
负责：ToolCall → Tool.execute() → ToolResult。不要操作 Registry。

---

# Provider Adapter

新增：`agent/providers/adapter.py`、`openai_adapter.py`、`anthropic_adapter.py`
ProviderAdapter 定义统一接口：`build_request()`、`parse_response()`、`tool_schema()`。

---

OpenAI Adapter 负责：Internal Messages → OpenAI Messages → OpenAI Response → Internal Response。Anthropic 同理。Runtime 不知道 Provider 格式。

---

# Internal Response

新增：`chat_response.py`
定义：`ChatResponse`，至少：`assistant_message`、`tool_calls`、`stop_reason`。LLMClient 永远返回 `ChatResponse`，不要返回 Provider Response。

---

# LLMClient

修改 `chat()` → `ChatResponse`。参数：`messages`、`tool_definitions`。不要 OpenAI Tool JSON，Adapter 负责转换。

---

# Agent Runtime

新增：`agent_runtime.py`
唯一入口：`run(session_id: str, user_message: str) → AssistantMessage`
注意：session_id 参数在当前 Step 中由 ChatService 传入，AgentRuntime 仅将其透传给 ContextBuilder 或 CompactionManager，自身不负责会话管理。
流程：append User → Compaction → ContextBuilder → LLM → Tool Calls? → ToolExecutor → Conversation追加 ToolCallMessage、ToolResultMessage → 重新构造Context → LLM → ... → Assistant → 结束

---

# Tool Loop

必须支持多个 Tool。例如：Search → Calculator → Weather → Assistant。不要限制一次 Tool。最大循环次数来自 `runtime.json` 的 `max_tool_iterations`，超过立即终止，返回错误。

---

# ContextBuilder

继续保持：System → Soul → Memory → Summary → Recent Turns。Recent Turn 如果包含 ToolCallMessage、ToolResultMessage，必须完整保留。Summary 绝不能包含 ToolCallMessage、ToolResultMessage。

---

# Conversation

Conversation 永远保存 Protocol Messages，不要 Provider Message。

---

# CLI

新增 `/tools`，输出所有 ToolDefinition。CLI 自己处理，不要发送 LLM。

---

# Atomic Task 1

实现 Runtime Message Protocol。Test：创建各种 Message，字段完整。
旧 Conversation 接口仍然可用，但新代码全部通过 Protocol Message 交互。

---

# Atomic Task 2

实现 Tool Protocol。Test：创建 ToolCall、ToolResult，正常。

---

# Atomic Task 3

实现 Tool Registry。Test：注册多个 Tool，definitions() 正确。

---

# Atomic Task 4

实现 ProviderAdapter。先完成 OpenAI Adapter。Mock Response，正确转换 ChatResponse。

---

# Atomic Task 5

实现 Anthropic Adapter。Mock Response，转换正确。

---

# Atomic Task 6

修改 LLMClient，返回 ChatResponse，不要 Provider JSON。

---

# Atomic Task 7

实现 ToolExecutor。Test：Echo Tool，执行成功。

---

# Atomic Task 8

实现 AgentRuntime。支持一次 Tool。Test：Search Tool，成功完成。

---

# Atomic Task 9

扩展 Tool Loop。支持多个 Tool，直到 Assistant。Test：三个 Tool，全部成功。

---

# Atomic Task 10

修改 ChatService。所有聊天进入 AgentRuntime，不要直接调用 LLM。

---

# Atomic Task 11

异常处理。Tool 不存在：生成 ToolResult(is_error=True)，继续 LLM。Tool 崩溃：生成 Error Result。LLM 崩溃：继续保留 Conversation。Tool 无限循环：超过 max_tool_iterations，终止。

---

# 最终验收

## Runtime
✔ Runtime 与 Provider 解耦
✔ Runtime 不认识 OpenAI
✔ Runtime 不认识 Anthropic

---

## Message
✔ Conversation 保存 Protocol Message
✔ 不保存 Provider Message

---

## Tool
✔ ToolDefinition
✔ ToolCall
✔ ToolResult
全部 Provider 无关。

---

## Adapter
✔ OpenAI Adapter
✔ Anthropic Adapter
统一接口。

---

## Agent
✔ 多 Tool
✔ Agent Loop
✔ 最大循环保护

---

## Context
✔ Summary 不包含 Tool
✔ Recent Turns 保留完整 Tool 链

---

## Code
✔ Runtime 不依赖 Provider
✔ Registry 不依赖 Provider
✔ Tool 不依赖 Provider
✔ Adapter 是唯一 Provider 相关模块

---

## README
确认 Step5 全部完成。不要实现 Gateway、Scheduler、Workspace、Approval、Skill。

---

# Forbidden

禁止新增：Gateway、Scheduler、Workspace、Approval、Skill、GUI。全部禁止。

---

完成全部验收后，仅输出：
```
Step5 completed successfully.
```