# SJTUClaw Architecture —— Step 1

## 概述

Step 1 在 Step 0 的基础上实现了最小 CLI 多轮对话能力。程序能够持续读取用户输入，保存本次运行期间的历史消息，每轮请求发送完整历史。

## 新增模块

```
agent/runtime/
├── conversation.py    # 对话历史管理
├── chat_service.py    # 协调层
```

## 模块职责

### Conversation

- 维护内存中的 `messages: list[dict]`，顺序为 user, assistant, user, assistant...
- `appendUser(text)`: 追加用户消息
- `appendAssistant(text)`: 追加助手消息
- `messages()`: 返回历史副本
- `clear()`: 清空历史
- 不知道 LLM、CLI、main

### ChatService

- 协调 Conversation + LLMClient
- `send(user_text) -> assistant_text`: 用户输入 → 加入历史 → 发送完整历史 → 保存回复 → 返回
- LLM 失败时不追加空 assistant，用户消息保留
- 不知道 stdin、stdout

### main.py（修改）

- while True 循环
- 读取 stdin，判断命令，调用 ChatService，输出结果
- 支持 `/exit` 退出

## 依赖关系

```
main → ChatService → Conversation → LLMClient
```

- main 不知道 Conversation 内部
- ChatService 不知道 CLI
- Conversation 不知道 LLM
- 无循环依赖
