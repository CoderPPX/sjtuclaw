# SJTUClaw Architecture —— Step 5

## 概述

Step 5 实现了 Provider 无关的 Agent Runtime + Tool Calling。Runtime 不依赖任何具体 Provider，所有消息和 Tool 操作使用内部协议，通过 Adapter 层转换。

## 整体架构

```
User → ChatService → AgentRuntime → CompactionManager → ContextBuilder
                                        ↓
                                   ProviderAdapter → LLM → ProviderAdapter
                                        ↓
                                   ToolExecutor (if tool calls)
                                        ↓
                              Conversation.addMessage(ToolCall/Result)
                                        ↓
                                   Agent Loop (continue) → LLM → Final Assistant
```

## 新增模块

### Runtime Message Protocol

```
agent/runtime/
├── Messages.py         # BaseMessage, User, Assistant, System, ToolCall, ToolResult
├── AgentRuntime.py    # Agent Loop + Tool Loop
├── ChatResponse.py    # ChatResponse dataclass
```

### Tool Protocol

```
agent/tools/
├── ToolDefinition.py  # ToolDefinition (provider-agnostic)
├── ToolCall.py        # ToolCall
├── ToolResult.py      # ToolResult
├── Tool.py             # Abstract Tool base class
├── ToolRegistry.py    # Tool Registry
├── ToolExecutor.py    # Tool Executor
```

### Provider Adapter

```
agent/providers/
├── ProviderAdapter.py          # Abstract ProviderAdapter interface
├── OpenAIAdapter.py        # OpenAI Adapter
├── AnthropicAdapter.py    # Anthropic Adapter
```

### Internal Response

```
agent/runtime/
└── ChatResponse.py    # ChatResponse(assistant_message, tool_calls, stop_reason)
```

## 关键设计决策

1. **Conversation 升级**：内部存储从 `list[dict]` 升级为 `list[BaseMessage]`，保留旧接口兼容
2. **Adapter 模式**：Runtime 永远处理 Internal Messages，ProviderAdapter 是唯一感知 Provider 的模块
3. **Agent Loop**：支持多 Tool 轮流调用，超过 max_tool_iterations 终止
4. **Tool 错误处理**：Tool 不存在→ToolResult(is_error=True)，Tool 崩溃→Error Result，继续 Agent Loop
5. **Context 保持**：Summary 不包含 Tool 内容，Recent Turns 保留完整 Tool 链

## 依赖关系

```
AgentRuntime → LLMClient → ProviderAdapter
AgentRuntime → ToolExecutor → ToolRegistry → Tool
AgentRuntime → ContextBuilder → SessionManager → MemoryStore
```
