# PydanticAI Backend 当前架构与迁移状态

## 当前运行路径

```text
React / FastAPI / CLI / Pet / Feishu / Scheduler
                         │
                         ▼
PydanticConversationRunner
  ├── PydanticAI Agent
  ├── RunRegistry
  │     ├── owner lock
  │     ├── workspace lease
  │     ├── cancellation token
  │     └── global concurrency capacity
  ├── InteractionBroker
  ├── PermissionPolicy
  ├── SQLite ConversationRepository
  └── PydanticAI / typed workspace toolsets
```

FastAPI `/chat` 和 `/chat/stream` 已经只使用 PydanticAI runner；旧线程式 Gateway stream fallback 已删除。SSE 对外仍使用项目自己的稳定事件 DTO，不暴露 PydanticAI 内部消息类型。

Session/Chat Gateway CRUD 和新的 runner 使用 `data/sjtuclaw.db`。启动时会将旧 `data/sessions/*.json` 与 `data/chats/*.json` 导入 SQLite；旧 JSON 保留为恢复来源，不会被删除。

## 已交给成熟库的能力

- Agent loop、model request、tool calling、tool schema validation、tool retries：PydanticAI。
- OpenAI-compatible 和 Anthropic model wire format：PydanticAI provider。
- streaming event、cancellation、deferred approval：PydanticAI。
- MCP stdio/HTTP toolset：PydanticAI `MCPToolset`。
- HTTP provider retry：PydanticAI retry extra 可用。
- SQLite transaction/WAL：Python 标准库。
- asyncio owner/workspace coordination：Python 标准库。

## 项目继续维护的能力

- Session/Chat policy 和 stable REST/SSE protocol。
- SQLite migration、CAS revision、owner/run/interactions audit。
- Workspace path sandbox、权限 policy、approval/ask interaction broker。
- Coding tools、attachments、skills、memory、scheduler、Canvas、Shuiyuan、workflow。
- React owner-scoped run state 和 AbortController。

## 当前兼容边界

Workspace file/search/shell、attachment/download、MCP、Canvas、Shuiyuan、Workflow、Skill 和 deferred interaction 主路径都使用 PydanticAI typed toolsets。旧领域 Tool 文件只保留给历史测试，不由生产容器加载。

`AgentRuntime`、旧 Provider Adapter、旧 Tool protocol/registry/executor 仍保留给历史兼容测试使用；应用入口不再导入或创建它们。旧 MCP client/adapter 已删除，生产 provider 请求也不再经过旧 `LLMClient`。

## 并发与取消

- 不同 owner 可并发。
- 同一 owner 由 keyed asyncio lock 串行。
- 同一 canonical workspace 的 Session run 由 workspace lease 串行。
- Chat 不占用 workspace lease。
- 每个 run 使用独立 PydanticAI CancellationToken。
- approval/ask wait 通过 InteractionBroker Future，abort 会唤醒 pending interaction。
- Shell 使用 process group，timeout/cancellation 会清理 subprocess group。
- backend 要求单进程/单 Uvicorn worker；跨进程 broker/lock 尚未实现。

## 运行与安装

项目依赖使用全局 Python 安装，核心新增依赖为：

```text
pydantic-ai-slim[openai,anthropic,mcp,retries]>=2.31,<3
anyio>=4.7,<5
```

推荐启动前确认：

```bash
python -c 'import pydantic_ai; print(pydantic_ai.__version__)'
```

不要使用多个 Uvicorn worker。

## 验证命令

```bash
python -m unittest discover -s tests -v
python -m compileall -q agent app gateway tests
npm run test:webgui
npm run check:webgui
git diff --check
```

当前基线：616 Python tests、17 Web tests 全部通过；环境仍可能报告既有 Starlette/httpx deprecation 和未关闭 event loop warning，但不能有测试失败。
