# SJTUClaw PydanticAI Backend 重构执行方案

> 本文是可直接交给编码模型执行的主方案，也是本次重构的验收规范。
> 执行时必须按阶段推进；每个阶段通过对应测试门禁后，才能进入下一阶段。
> 本文基于仓库 `2f7c351`、分支 `reframe/pydantic-backend` 的现状制定。

## 0. 已确认的架构决策

用户已经确认以下选择，不要再次询问，也不要自行改回其他方案：

1. 使用 PydanticAI 2.x 作为主要 Agent Framework。
2. 使用 `pydantic-ai-slim`，只安装 OpenAI、Anthropic、MCP 和 retry 所需 extras。
3. 使用 SQLite（Python 标准库 `sqlite3`）替换 Session/Chat 的逐文件 JSON 主存储。
4. 迁移时保留旧 JSON 只读备份，不立即删除用户数据。
5. 同一 owner 的 run 必须串行；不同 owner 可以并发。
6. 同一 canonical workspace 下的多个 Session，整个 Agent run 串行执行。
7. 不使用全局锁串行所有 Agent。
8. 首期只支持单进程、多 async run；不支持多个 Uvicorn worker。
9. 首期不引入 PydanticAI Harness。
10. Git 能力首期保持为受权限控制的 Shell/Git CLI，不新增 Git framework。
11. Web、CLI、桌宠、飞书、Scheduler 最终都切换到同一套新 backend，不长期保留双 runtime。
12. 不引入 LangChain、LangGraph、Pi、SQLAlchemy 或其他重复 Agent Runtime/ORM framework。
13. 不新增 Node.js backend/runtime；React 现有构建链不属于 backend 运行依赖。
14. 不把 PydanticAI 内部消息或事件对象直接暴露给 frontend。

## 1. 执行纪律

### 1.1 每次只推进一个阶段

编码模型每次开始工作时必须：

1. 完整阅读本文。
2. 检查当前 branch、worktree 和最近提交。
3. 确认上一个阶段的 exit criteria 是否已经满足。
4. 只实施当前阶段，不顺手提前删除后续模块。
5. 先写或更新测试，再完成实现。
6. 运行当前阶段测试和回归测试。
7. 汇报修改、验证结果、尚未解决的问题和下一阶段。

除非用户明确要求，不要创建 commit、push、merge 或更新 Graphify 输出。

### 1.2 不允许猜测第三方 API

PydanticAI 当前目标版本为：

```text
pydantic-ai-slim[openai,anthropic,mcp,retries]>=2.31,<3
```

在第一次实现任何 PydanticAI 调用前，必须在当前虚拟环境安装目标依赖，并用实际导入/签名确认 API。遇到文档和安装版本不一致时，以已安装的 2.x stable API 和官方文档为准，不允许凭印象写兼容层。

必须参考的官方文档：

- Agent、stream events、cancellation：<https://pydantic.dev/docs/ai/core-concepts/agent/>
- Message history：<https://pydantic.dev/docs/ai/core-concepts/message-history/>
- Function tools：<https://pydantic.dev/docs/ai/tools-toolsets/tools/>
- Advanced tools、sequential execution：<https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/>
- Toolsets：<https://pydantic.dev/docs/ai/tools-toolsets/toolsets/>
- Deferred tools / approval：<https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/>
- Timeouts：<https://pydantic.dev/docs/ai/core-concepts/timeouts/>
- Retries：<https://pydantic.dev/docs/ai/core-concepts/retries/>
- OpenAI-compatible models：<https://pydantic.dev/docs/ai/models/openai/>
- Anthropic：<https://pydantic.dev/docs/ai/models/anthropic/>
- MCP client：<https://pydantic.dev/docs/ai/mcp/client/>

### 1.3 禁止长期保留迁移壳

允许在迁移中短暂并存新旧实现，但最终不允许留下：

- `LegacyAgentAdapter`
- `PydanticAgentAdapter`
- 双份 Tool Registry
- 双份 Session/Chat Store
- 通过大量 wrapper 继续调用旧 AgentRuntime
- feature flag 永久选择 legacy/pydantic backend

迁移桥只能存在于尚未完成的中间阶段；Phase 8 必须删除。

## 2. 重构目标

最终请求路径必须变成：

```text
React / CLI / Pet / Feishu / Scheduler
                    │
                    ▼
              stable app protocol
                    │
                    ▼
              ConversationRunner
          ┌─────────┼──────────┐
          ▼         ▼          ▼
     RunRegistry  SQLite   PydanticAI Agent
       │           Repo         │
       │                        ├── Model
       │                        ├── FunctionToolsets
       │                        ├── Message history
       │                        ├── Streaming events
       │                        └── CancellationToken
       ▼
 owner lock + workspace lease + interaction futures
```

最终 backend 的职责边界：

- PydanticAI：Agent Loop、模型请求、provider 消息格式、tool calling、参数校验、tool retry、stream event、cancellation message repair、message serialization。
- FastAPI：HTTP/SSE、请求校验、连接生命周期、稳定 DTO。
- 项目代码：Session/Chat policy、Workspace、权限、Coding Tools、附件、Skills、Memory、Scheduler、领域 Integration、持久化策略、frontend protocol。
- Python 标准库：SQLite、文件原子写、asyncio lock/task/subprocess、logging。
- APScheduler：http 之外的定时触发。
- HTTPX：项目自己的 Canvas/Shuiyuan/下载 HTTP client。

## 3. 当前必须修复的已知问题

实施时不能只做 API 替换，必须验证这些问题已经消失：

1. `AgentRuntime.py` 同时承担 agent loop、provider、tools、stream、approval、abort、compaction 和 persistence。
2. `GatewayServer.chat()` 在 async route 内直接调用同步 runtime，可能阻塞 FastAPI event loop。
3. `/chat/stream` 每次请求创建 daemon thread 和 `asyncio.Queue` 桥。
4. Chat/Session metadata save 可能用旧 message snapshot 覆盖新 history。
5. 正在运行的 Chat/Session 可以被删除。
6. owner busy check 和真正 mutation 之间存在 TOCTOU。
7. 不同 Session 共享 Workspace 时没有一致性控制。
8. approval/ask_user 通过 JSON 文件轮询，长期占用线程。
9. abort 不能传播到同步 HTTP、Tool 和 subprocess。
10. `subprocess.run(timeout=...)` 不保证清理整个子进程树。
11. Web UI 只有一个 `streamAbortRef`，多 owner 并发时可能 abort 错浏览器 stream。
12. SSE 断开后 backend run 可能继续孤立运行。
13. MCP 通过自研 sync/async bridge 和短连接重复实现成熟能力。
14. Tool 参数验证只覆盖 required/basic type，无法提供完整 Pydantic validation。
15. Provider Adapter 手动维护 OpenAI/Anthropic tool/message pairing，维护面过大。

## 4. 不变量与兼容边界

### 4.1 Session / Chat

- `Session` 必须绑定 immutable workspace。
- `Chat` 必须保持 workspace-free。
- Chat 不得获得 workspace/file/shell/Skill script 权限。
- Session 和 Chat 都保留 title、model selection、approval mode、created/updated time。
- Session/Chat ID 不改变。
- frontend 已有 Session/Chat REST 路径尽量保持不变。

### 4.2 并发

- 不同 owner、不同 workspace 可以真正同时运行。
- 相同 owner 不允许两个交叉执行的 turn。
- 不同 Session 若 canonical workspace 相同，则完整 run 串行。
- Chat 不获取 workspace lease。
- abort 一个 owner 不得影响其他 owner。
- 一个 run 的异常不得取消同 event loop 中的其他 run。

### 4.3 Streaming

Frontend SSE 类型继续保持：

```text
text
done
tool_call
tool_result
status
approval_required
approval_auto_approved
ask_user
image
error
```

允许新增但不能替换旧类型：

```text
run_started
run_finished
```

### 4.4 数据

- 旧 `data/sessions/*.json`、`data/chats/*.json` 必须可迁移。
- 迁移失败时不能损坏或删除原文件。
- 附件二进制继续放文件系统，不存入 SQLite history blob。
- PydanticAI 内部 message JSON 只能作为 backend persistence format，不能成为 frontend contract。

### 4.5 权限

- `read_only` 不需要人工 approval。
- `workspace_write`、`external_write`、`shell` 继续受 permission policy 控制。
- `require_confirm` 的高后果 external write 在 `full` mode 下仍需确认。
- `accept_edits` 只能自动批准 workspace write，不能自动批准 shell/external write。
- deny rule 优先于 mode 和 allow rule。
- forged frontend history/tool call 不能成为授权依据。

## 5. 建议的最终文件边界

不要为了匹配下面的文件名机械重写；如果现有文件可直接承载职责，应优先复用。最终职责应接近：

```text
agent/
  conversations/
    Conversation.py              # Pydantic domain record，统一 Session/Chat metadata
    ConversationRepository.py    # SQLite schema、CRUD、CAS、migration
  runtime/
    ConversationRunner.py        # 唯一 Agent turn orchestrator
    RunRegistry.py                # owner lock、workspace lease、active token
    Events.py                     # 项目稳定 RuntimeEvent DTO，不含 PA 内部类型
  providers/
    ModelConfig.py                # 保留现有 frontend config schema
    ModelCatalog.py               # resolve 为 PydanticAI Model + ModelSettings
  approval/
    PermissionPolicy.py           # 纯决策，无 IO、无等待
    InteractionBroker.py          # async Future + persisted audit
  tools/
    WorkspaceTools.py             # typed async functions + FunctionToolset
    SkillTools.py
    SkillResourceTools.py
    WorkflowTools.py
  integrations/
    canvas/                       # async clients/functions
    shuiyuan/                     # async clients/functions
    mcp/                          # config -> MCPToolset；不保留自研 client
gateway/
  GatewaySchemas.py               # frontend REST DTO
  GatewayServer.py                # async run + SSE event mapping
```

必要应用边界只有：

- `ConversationRunner`
- `RunRegistry`
- `ConversationRepository`
- `PermissionPolicy`
- `InteractionBroker`

不要再创建 Manager/Factory/Adapter 层级。

## 6. 依赖计划

更新 `requirements.txt`：

```text
pydantic>=2.12,<3
pydantic-ai-slim[openai,anthropic,mcp,retries]>=2.31,<3
httpx[socks]
```

现有 `openai`、`anthropic` 可由 PydanticAI extras 安装，不再重复单列，除非 pip resolver 或项目直接 import 明确要求保留版本约束。

继续保留：

- FastAPI / Uvicorn
- APScheduler
- PyYAML
- 文档/附件相关库
- Textual/Rich、PyQt、Lark SDK

不要安装：

- `pydantic-ai` full package
- `pydantic-ai-harness`
- Logfire
- AG-UI
- SQLAlchemy / SQLModel / aiosqlite
- LangChain / LangGraph
- Redis/PostgreSQL client
- 新 Node.js package 作为 backend 依赖

## 7. 核心数据模型

### 7.1 OwnerKey

必须使用 owner type + ID，不能只用裸 UUID：

```python
OwnerType = Literal["session", "chat"]

class OwnerKey(BaseModel):
    owner_type: OwnerType
    owner_id: str

    @property
    def lock_key(self) -> str:
        return f"{self.owner_type}:{self.owner_id}"
```

### 7.2 ConversationRecord

统一 Session/Chat metadata，但不能让 Chat 获得 workspace：

```text
owner_id
owner_type
title
workspace_path | None
approval_mode
model_selection
history: list[ModelMessage]
presented_attachment_ids
skill_usage
created_at
updated_at
version
```

校验规则：

- Session 的 workspace_path 必须是现有目录的 canonical path。
- Chat 的 workspace_path 必须为 `None`。
- title 非空。
- version 非负。
- model selection 继续使用现有 v3 schema。

### 7.3 RunDeps

`RunDeps` 是一次 run 的不可共享上下文，不是新的全局 Service Locator：

```text
owner_key
run_id
workspace_path
approval_mode
model capabilities
attachment service
skill registry
permission policy
interaction broker
event sink
```

Tool 通过 `RunContext[RunDeps]` 获取 owner/workspace，不再修改 `ToolCall.sessionId`。

### 7.4 RuntimeEvent

RuntimeEvent 使用项目自己的 Pydantic DTO/discriminated union。字段必须与现有 SSE payload 对齐。PydanticAI event 只在 `ConversationRunner`/Gateway mapper 内部出现。

## 8. SQLite 设计

### 8.1 数据库位置

```text
data/sjtuclaw.db
```

### 8.2 Schema

建议最小 schema：

```sql
CREATE TABLE schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE conversations (
    owner_type TEXT NOT NULL CHECK (owner_type IN ('session', 'chat')),
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL,
    workspace_path TEXT,
    approval_mode TEXT NOT NULL,
    model_selection_json TEXT,
    history_json TEXT NOT NULL,
    presented_attachment_ids_json TEXT NOT NULL,
    skill_usage_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (owner_type, owner_id),
    CHECK (
        (owner_type = 'session' AND workspace_path IS NOT NULL) OR
        (owner_type = 'chat' AND workspace_path IS NULL)
    )
);

CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    owner_type TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL,
    usage_json TEXT,
    error TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY (owner_type, owner_id)
      REFERENCES conversations(owner_type, owner_id)
      ON DELETE CASCADE
);

CREATE TABLE interactions (
    interaction_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('approval', 'ask_user')),
    status TEXT NOT NULL,
    tool_call_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    resolution_json TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX runs_owner_idx
ON runs(owner_type, owner_id, started_at);

CREATE INDEX interactions_run_idx
ON interactions(run_id, status);
```

### 8.3 SQLite 规则

- 启用 `PRAGMA foreign_keys=ON`。
- 启用 WAL。
- 设置合理 `busy_timeout`。
- 每个 repository operation 使用短连接或短事务。
- 不在 model/tool/approval 等待期间持有 database transaction。
- repository 的阻塞 sqlite 操作通过 `asyncio.to_thread()` 执行。
- 不共享一个 `check_same_thread=False` 的裸 connection 给所有协程。
- 更新 conversation 时使用 CAS：`WHERE version = expected_version`。
- CAS 失败必须抛出明确 conflict，不能覆盖。

### 8.4 History serialization

必须使用 PydanticAI 导出的 `ModelMessagesTypeAdapter`，不要手写 PydanticAI message JSON：

```text
ModelMessagesTypeAdapter.dump_json(...)
ModelMessagesTypeAdapter.validate_json(...)
```

具体方法名以安装版本实际 API 为准。

### 8.5 旧 JSON migration

迁移必须独立、幂等、可测试：

1. 若 SQLite 中已存在相同 owner，默认跳过，不覆盖。
2. 读取旧 Session/Chat JSON。
3. 转换 metadata。
4. 将旧 message 序列转换为 provider-safe PydanticAI message history。
5. 连续 `ToolCallMessage` 必须组合成同一 ModelResponse 的多个 ToolCallPart。
6. 对应 ToolResult 必须组合成后续 ModelRequest 的 ToolReturnPart。
7. 发现 orphan tool call 时写入明确 aborted/failed return，或按 PydanticAI repair API 修复；不能静默删除。
8. 转换后通过 `ModelMessagesTypeAdapter` round-trip 校验。
9. 写 SQLite。
10. 将迁移结果和错误写日志。
11. 不移动、不修改、不删除原 JSON。

首次启动 migration 失败时：

- 对失败 owner 报警并跳过。
- 其他 owner 仍可导入。
- 不得启动一个同时读写 SQLite 和旧 JSON 的混合 owner。

## 9. RunRegistry 并发设计

### 9.1 进程模型

首期明确约束：一个 backend process，一个 asyncio event loop，多并发 run。

- README 和启动帮助必须说明不能使用 `uvicorn --workers > 1`。
- 若检测到 `WEB_CONCURRENCY > 1`，启动失败并给出明确错误。
- 不用 SQLite polling 模拟跨进程 cancellation/approval。

### 9.2 Owner lock

按 `OwnerKey.lock_key` 保存 `asyncio.Lock`。

两种 acquisition policy：

- UI/API send：若 owner active，立即返回 `409 owner_busy`。
- Scheduler：允许排队，状态先记 `queued`，取得锁后变 `running`。

禁止：

- `isOwnerBusy()` 后再 mutation。
- 在 router 中直接操作 repository 绕开 owner lock。
- rename/delete/model update 与 run 使用不同锁。

### 9.3 Workspace lease

Session run 在 owner lock 之后，按 canonical workspace path 获取 workspace `asyncio.Lock`。

固定锁顺序：

```text
owner lock -> workspace lock -> active token registration
```

任何代码不得反向获取，以免 deadlock。

Workspace lease 覆盖：

- model request
- tool execution
- approval/ask wait
- compaction
- final persistence

Chat 不获取 workspace lock。

### 9.4 Active run

active map 至少保存：

```text
run_id
owner_key
cancellation_token
status
started_at
interaction_ids
```

注册和删除必须在 `try/finally` 中。

Abort：

- 按 owner key 找 active run。
- 调用该 run 的 PydanticAI `CancellationToken.cancel()`。
- cancellation token 每个 run 新建，不复用。
- abort 幂等。
- abort 不获取 owner/workspace lock。

### 9.5 Metadata/delete

- title rename：获取 owner lock 后更新。
- model selection：owner active 时返回 409；idle 时在 owner lock 内更新。
- delete：owner active 时返回 409；idle 时在 owner lock 内数据库级 cascade。
- compact：作为 owner operation 获取 owner + workspace lock。

## 10. ModelCatalog 重构

### 10.1 保持 frontend config

现有 `config/models.json` version 3 格式保持兼容：

```text
providers
protocol=openai_chat|anthropic_messages
base_url
api_key
models
capabilities.tools
capabilities.vision
reasoning
```

不要把 PydanticAI model string 暴露成新的 frontend 配置格式。

### 10.2 resolve 结果

`ModelCatalog.resolve(selection)` 返回 immutable run model context：

```text
selection
pydantic_ai Model
ModelSettings
capabilities
catalog revision
```

### 10.3 OpenAI-compatible

使用：

```text
OpenAIChatModel
OpenAIProvider(base_url=..., api_key=...)
```

不得默认切换到 Responses API，因为现有 provider 配置明确表示 `openai_chat`，且很多兼容服务只实现 Chat Completions。

### 10.4 Anthropic

使用 `AnthropicModel` 和显式 provider/client。必须显式传入 `api_key`、`base_url`、timeout；不能依赖环境变量 fallback。

### 10.5 Reasoning compatibility spike

在删除旧 LLMClient 前，必须用 `httpx.MockTransport` 或 provider SDK mock 验证以下 wire config：

- `none`
- `reasoning_effort`
- `openrouter_reasoning`
- `anthropic_thinking`
- `enable_thinking`

对每种配置：

1. 验证最终 request body。
2. 验证 effort `low/medium/high/xhigh` 映射。
3. 验证不支持的组合返回配置错误，而不是静默忽略。

如果 PydanticAI 没有一等字段，允许使用其公开的 provider-specific settings/extra body；不允许恢复一整套 ProviderAdapter。

### 10.6 Generated image compatibility spike

当前 OpenAI-compatible 路径支持非标准 `message.images`。PydanticAI 是否保留该字段不能假设。

在删掉 `_extractImages()` 前必须：

- 构造兼容 provider response fixture。
- 验证 PydanticAI 是否输出 image/binary content event。
- 如果不支持，只允许实现一个窄范围、带测试的 provider response hook。
- 不允许为了这个字段保留旧 LLMClient/Agent loop。

## 11. PydanticAI Agent 配置

### 11.1 Agent 生命周期

创建一个可复用的 `Agent[RunDeps, str]`，每次 run 动态传入 model、deps、toolsets、history 和 settings。

Agent 本身不得保存 current Session、current Workspace、current model 或 selected skill。

### 11.2 Agent run

主路径使用 `run_stream_events()`，而不是只使用 `run_stream().stream_text()`，因为必须观察完整 tool-call/tool-result/final result 事件。

### 11.3 Tool execution 顺序

PydanticAI 默认可能并行执行同一 model response 中的多个 function tool。当前产品语义是顺序执行，且多个工具可能有副作用。

首期整个 run 必须使用 framework 的 sequential tool-call execution mode：

```text
agent.parallel_tool_call_execution_mode('sequential')
```

或安装版本提供的等价公开 API。不要只依赖 provider 的 `parallel_tool_calls=False`，因为 provider 仍可能返回多个 call，framework execution 也必须串行。

后续只有通过独立一致性测试后，才允许特定 read-only tool 并行。

### 11.4 Retry

- Tool 参数 validation failure：由 PydanticAI 自动生成 retry prompt。
- Tool 希望模型修正参数：抛 `ModelRetry`。
- Tool 业务失败且不应自动重试：抛 `ToolFailed`。
- 未知异常：传播并结束当前 run，不吞掉。
- 默认 tool retry budget 为 1，output retry budget 为 1。
- HTTP transport retry 与 Agent/tool retry 分开配置，不能叠加成无限重试。

### 11.5 Usage limits

新增 runtime config：

```text
max_model_requests_per_run
max_tool_calls_per_run
max_total_tokens_per_run (可选，0 表示不限制)
max_concurrent_runs
model_request_timeout_seconds
agent_run_timeout_seconds
```

旧 `max_tool_calls_per_turn` 不得静默改成新语义：

- 配置 API 暂时继续接受旧字段。
- 启动时发 deprecation warning。
- 若新字段缺失，使用明确默认值，不把旧值 5 直接当作整个 run 上限。
- 文档和 Settings UI 改为 `max_tool_calls_per_run`。

### 11.6 Run timeout

- 单个 model request：`ModelSettings.timeout`。
- 单个 tool：PydanticAI tool timeout，或工具自己的 async timeout。
- 整个 run：Python 3.11+ 可用 `asyncio.timeout()`；为保持仓库当前 Python 3.10+ 兼容，生产实现统一使用 PydanticAI 已依赖的 `anyio.fail_after()`，不要另造 timeout helper。
- Shell subprocess：工具内部 timeout + process-group cleanup。

## 12. Message history、附件与 Compaction

### 12.1 Canonical history

SQLite 中的 canonical history 使用 PydanticAI `list[ModelMessage]`。

不再保留：

- `BaseMessage`
- `Conversation`
- `ToolCallMessage`
- `ToolResultMessage`
- provider-specific message adapter

### 12.2 Frontend message projection

从 PydanticAI history 投影现有 UI 消息：

- UserPromptPart -> `type=user`
- TextPart -> `type=assistant`
- ToolCallPart -> `type=tool_call`
- ToolReturnPart/failed outcome -> `type=tool_result`
- System/instruction/compaction internal part 默认不暴露，除非当前 UI 已显示等价 system message。

Projection 必须有 snapshot tests，确保 frontend 不依赖 PydanticAI class name。

### 12.3 Attachment references

禁止把图片原始 bytes 持久化到 `history_json`。

采用以下流程：

1. User prompt 中保存 attachment ID metadata。
2. run 前复制 history 并按 ID 从 AttachmentService hydrate `BinaryContent`。
3. 当前新图片也以 `BinaryContent` 发送。
4. run 结束持久化前 strip binary bytes，只保留 ID metadata。
5. 历史图片下一轮仍能重新 hydrate。
6. 非视觉模型遵循当前 skip/notice 行为。

必须测试 JSON 中不存在图片 base64/bytes。

### 12.4 System prompt、Soul、Memory、Skills

改成每次 run 动态 instructions：

```text
system prompt
soul
memory
skill index
attachment manifest
explicit selected skill content
vision constraint
```

模型自主选择 skill 时，`select_skill` tool 返回完整 skill context 作为 tool result，并记录 usage；不要在 Agent 全局或 Session mutable field 中保存 `selectedSkill`。

### 12.5 Compaction

首期不安装 Harness。实现一份小型、直接处理 `ModelMessage` 的 compaction policy：

1. 保证 tool call/return pairing。
2. 优先清空或截断旧 tool results。
3. 再按完整 user-led turns 选择旧历史。
4. 使用无工具 PydanticAI Agent 生成 summary。
5. summary 作为明确的 compaction/system part 保存。
6. 完整旧历史可以写 archive/audit，但不继续进入 active context。
7. 手动 `/compact` 和自动 compaction 共用同一实现。

不要复制当前 400+ 行 TokenEstimator/TurnWindow/CompactionManager。若不能可靠获取 model context window，使用配置中的显式 token threshold 和保守估算，并将该风险写入 TODO。

## 13. Toolsets 重构规则

### 13.1 通用规则

每个 Tool 迁移为有明确类型的 async function：

```python
async def read_file(
    ctx: RunContext[RunDeps],
    path: str,
    max_bytes: int = 200_000,
) -> str:
    ...
```

- 参数用 Python 类型和 Pydantic model，不手写基础 JSON Schema。
- docstring 说明行为和参数。
- 有副作用工具设置 metadata：safety、contexts、integration、require_confirm、adds_images。
- 所有 write/shell/external side-effect tool 设置 `sequential=True`。
- Tool 不返回自研 ToolResult；成功返回可序列化值，业务失败抛 `ToolFailed`。
- 不捕获 `CancelledError` 后继续工作。

### 13.2 Workspace tools

保留实际能力：

- get_workspace
- current_time
- list_dir
- read_file
- search_file
- create_file
- overwrite_file
- edit_file
- new_shell
- run_command
- copy_attachment_to_workspace
- create_download
- read_attachment

### 13.3 文件安全

- 所有路径通过 canonical workspace resolver。
- 每次写入前再次验证 parent 和 symlink 边界。
- create/overwrite 使用 temp file + fsync + replace。
- edit 失败不能留下部分文件。
- 大文件读取和输出有明确 cap。
- search 优先使用可取消 subprocess（如 `rg`）且提供无 `rg` fallback；不要因为搜索引入大型库。

### 13.4 Shell

替换 `subprocess.run()` 为 `asyncio.create_subprocess_exec()`：

- 不使用 `shell=True` 拼接外层命令。
- 继续通过已验证的 shell profile wrapper 执行用户 command。
- POSIX 创建独立 process group/session。
- Windows 使用相应 process group flags。
- timeout/cancel：先 terminate group，再短暂等待，最后 kill group。
- 必须 drain stdout/stderr 并 await process。
- 输出 capped。
- cwd 运行前后验证 workspace。
- env/cwd 状态更新采用原子文件写。

### 13.5 HTTP integrations

Canvas/Shuiyuan 改为共享 `httpx.AsyncClient`：

- lifespan 创建/关闭。
- 所有方法 async。
- GET/HEAD 只对网络错误、429、明确 5xx 做 bounded retry。
- POST/PUT external write 默认不自动 retry，避免重复发帖/提交。
- timeout 和 cancellation 传播。
- client error 转成领域异常，再由 tool 转成 `ToolFailed`。

### 13.6 MCP

删除自研 MCP client/adapter，使用官方 `MCPToolset`：

- stdio
- Streamable HTTP
- 兼容已有 SSE 配置，但标记 deprecated
- tool name prefix
- init/read timeout
- lifecycle 由 FastAPI lifespan 或 toolset context 管理
- safety 使用 `ApprovalRequiredToolset` 或项目 permission predicate

将 `config/mcp.example.json` 改为 Python/HTTP 示例；不要新增 `npx`/Node backend 依赖。

## 14. PermissionPolicy 与 InteractionBroker

### 14.1 PermissionPolicy

从当前 ApprovalManager 提取为纯函数/纯对象，不读写文件、不等待：

```text
decide(tool metadata, arguments, approval mode, rules)
  -> allow(reason)
  -> deny(reason)
  -> require_approval(risk_hint)
```

优先级：

```text
deny rule
plan mode
full mode（require_confirm external write 除外）
allow rule
accept_edits workspace write
require approval
```

### 14.2 PydanticAI approval

- 自动 allow：发 `approval_auto_approved` event 后执行。
- deny：抛 `ToolFailed`，模型收到拒绝理由。
- require approval：抛 `ApprovalRequired` 或使用官方 approval-required wrapper。
- 已批准后通过 `ctx.tool_call_approved` 避免再次请求。

### 14.3 InteractionBroker

Broker 只管理当前进程内待处理 Future，并将 audit 写 SQLite：

```text
create(run_id, tool_call_id, payload) -> interaction_id + Future
resolve(interaction_id, decision)
cancel_for_run(run_id)
expire_due(now)
```

- 使用 `loop.call_soon_threadsafe` 兼容非 Web entrypoint 的 decision callback。
- resolve 幂等。
- unknown/already-resolved ID 返回明确 404/409。
- run cancel 时所有 pending Future 被取消/resolve aborted。
- startup 时数据库中残留 pending interaction 标记 `abandoned`，不尝试恢复不存在的 coroutine。

### 14.4 ask_user

使用 PydanticAI deferred external call + inline handler：

- Web/CLI/Pet 可交互入口 await Future。
- Scheduler/Feishu 若没有交互 UI，立即返回 unavailable/denied，不无限等待。
- answer option validation 保留。
- answer 成为正常 tool return。

## 15. ConversationRunner 流程

每个 run 必须严格遵循：

1. 校验 owner 和 request。
2. 按 source 选择 owner acquisition policy（reject 或 queue）。
3. 取得 owner lock。
4. Session 取得 workspace lease。
5. 从 SQLite 加载 ConversationRecord 和 version。
6. 创建 run row，状态 `running`。
7. 创建并注册新的 CancellationToken。
8. resolve immutable model context。
9. build RunDeps、instructions、toolsets、hydrated history 和 prompt。
10. 在 sequential tool execution mode 中启动 `run_stream_events()`。
11. 将 PydanticAI events 映射为项目 RuntimeEvents。
12. approval/ask 通过 deferred handler await Broker。
13. 成功后 strip binary，序列化 all_messages，以 expected version CAS 保存。
14. 保存 usage，run 状态 `completed`。
15. cancellation 时读取 `RunCancelled.all_messages()`，strip binary 后保存可恢复历史，run 状态 `cancelled`。
16. 外部 `CancelledError` 使用 PydanticAI 的 cancellation state helper 提取历史后重新抛出或正确结束 SSE。
17. 其他异常使用官方 `capture_run_messages()` 获取已完成消息；能安全保存则保存，run 状态 `failed`。
18. 无论结果如何，取消 pending interactions、移除 active run、释放 workspace/owner lock。

任何异常都不能覆盖原始异常，也不能让 active map/lock 泄漏。

## 16. FastAPI 与 SSE

### 16.1 全异步 route

- `/chat` 使用 `await runner.run(...)`。
- `/chat/stream` 直接消费 async event iterator。
- 不创建 per-request thread。
- 不在 async route 中调用 blocking provider/client。

### 16.2 SSE mapper

建立单一 mapper，覆盖至少：

- text part start/delta/end
- function tool call
- function tool result
- final run result
- approval/ask custom events
- image output
- cancellation
- usage limit
- unknown future event（安全忽略或 debug log，不崩溃）

PydanticAI minor release 可能增加 event variant，因此 mapper 不能用无 default 的封闭假设。

### 16.3 Disconnect

Streaming generator 必须在 `finally` 中：

- 判断 run 是否仍 active。
- 取消对应 token。
- await run cleanup，不留下 orphan task。

正常 UI owner 切换不会断开 fetch，所以后台 run 继续；真正页面关闭/网络断开会 cancel。

### 16.4 Error protocol

SSE error 保持：

```json
{"type":"error","detail":"...","code":"...","retryable":false}
```

不要把 traceback、API key、provider raw response 或本地敏感路径返回 frontend。

## 17. React 修复范围

本次不重做 UI，只修协议和并发正确性：

- `streamAbortRef` 改为 `AbortController` map，key 为 owner key/run ID。
- Abort 当前 owner 时只 abort 对应浏览器 reader。
- backend abort body 继续携带 `session_id`/`chat_id`。
- 收到 `run_started` 后将 run ID 绑定 owner。
- `finally` 只清理本 run 的 controller/state。
- 后台 owner event 不写入当前 owner messages。
- pending approval/ask 继续 owner-scoped。
- SSE terminal/error/disconnect 后 refresh durable history。

不引入 Redux、WebSocket、AG-UI 或新 frontend framework。

## 18. 其他入口迁移

### 18.1 CLI

- Textual worker 中运行统一 async ConversationRunner。
- UI 只消费项目 RuntimeEvent。
- approval/ask modal resolve InteractionBroker Future。
- Ctrl+C/abort 调用同一个 RunRegistry abort。

### 18.2 Pet

- QThread 内运行 async runner event loop。
- 只通过 Qt signal 穿线程传项目 RuntimeEvent 数据。
- 不把 PydanticAI event object 直接跨 Qt thread。

### 18.3 Feishu

- 继续一个消息一个 worker，但 worker 内运行统一 async runner。
- Chat owner consistency 仍由 RunRegistry 保证。
- Feishu 默认视为 unattended；不能等待 Web approval/ask。
- external write 权限保持明确策略。

### 18.4 Scheduler

- Scheduler trigger 使用 queue acquisition policy。
- 任务 status：queued -> running -> completed/failed/cancelled。
- Scheduler stop/delete 不杀其他 owner。
- shutdown 时停止接收新任务并取消/等待 active scheduled runs。

## 19. 分阶段实施与测试门禁

### Phase 0：Baseline 与 characterization tests

目标：不改 runtime 行为，先冻结接口和复现已知 bug。

新增建议测试：

```text
tests/test_backend_contract.py
tests/test_gateway_concurrency.py
tests/test_workspace_consistency.py
tests/test_sse_disconnect.py
tests/test_persistence_conflicts.py
```

必须覆盖：

- 当前 Session/Chat response schema snapshot。
- 当前 SSE payload snapshot。
- 非流式 `/chat` 不应阻塞 `/health`/abort（旧实现预计失败，可先标 expected failure）。
- metadata stale overwrite reproducer。
- delete-running-owner reproducer。
- global frontend AbortController bug用纯 JS helper test 表达。

Exit criteria：

- baseline 全测试结果已记录。
- 新测试能稳定复现目标问题，不依赖真实网络。
- 所有临时 expected-failure 都带对应 Phase 注释；问题修复后必须删除 expected-failure 标记，不能让它永久掩盖回归。
- 未修改生产 runtime。

### Phase 1：Dependency/API spikes

目标：确认 PydanticAI 2.x 实际 API 和 provider 兼容性。

只建立最小测试/spike，不接生产 route：

- TestModel/FunctionModel 基本 run。
- run_stream_events text/tool event 顺序。
- sequential tool execution。
- CancellationToken 在 model/tool wait 中取消。
- RunCancelled history round-trip。
- deferred approval inline handler。
- external deferred ask result。
- OpenAI custom base_url request。
- Anthropic custom base_url request。
- reasoning wire matrix。
- multimodal BinaryContent round-trip。
- generated image fixture。
- MCPToolset config/lifecycle。

建议新增：

```text
tests/test_pydantic_ai_spikes.py
tests/test_pydantic_model_catalog.py
tests/test_pydantic_deferred_tools.py
```

Exit criteria：

- 所有目标 API 以安装版本真实测试通过。
- 不确定的 API 已记录为明确 blocker 或采用公开替代方案。
- 不引入 Harness。

### Phase 2：SQLite ConversationRepository

目标：新 persistence 可独立工作，旧 runtime 暂不切换。

实施：

- schema/init。
- ConversationRecord。
- CRUD/list/CAS/delete cascade。
- history serialization。
- old JSON migration。
- startup interrupted-run reconciliation。

新增建议测试：

```text
tests/test_conversation_repository.py
tests/test_conversation_migration.py
tests/test_conversation_history_codec.py
```

必须覆盖：

- Session/Chat round-trip。
- CAS conflict。
- transaction rollback。
- malformed JSON owner 隔离。
- migration 幂等。
- orphan tool call repair。
- binary attachment bytes 不进入 SQLite。
- delete cascade run/interaction。
- concurrent different owner writes 不丢失。

Exit criteria：

- repository tests 通过。
- migration 不修改旧文件。
- 新 repository 尚未成为双写主路径。

### Phase 3：RunRegistry、PermissionPolicy、InteractionBroker

目标：先独立证明并发状态机正确。

新增建议测试：

```text
tests/test_run_registry.py
tests/test_workspace_leases.py
tests/test_permission_policy.py
tests/test_interaction_broker.py
```

使用 `asyncio.Event`、Barrier 和受控 Future，禁止依赖长 sleep。

必须覆盖：

- 不同 owner 并行进入。
- 同 owner reject/queue 两种行为。
- 同 workspace 不同 owner 串行。
- 不同 workspace 并行。
- Chat 不等 workspace lock。
- lock acquisition cancellation。
- abort race-before-registration。
- abort 幂等。
- interaction approve/reject/answer/expire/abort。
- startup abandon pending interactions。
- fixed lock order 无 deadlock。

Exit criteria：

- 所有 race 测试可重复运行 50 次。
- 无 task/lock/Future 泄漏 warning。

### Phase 4：ModelCatalog 与基础 PydanticAI Runner

目标：无工具的 Session/Chat run 可用。

实施：

- ModelCatalog resolve。
- RunDeps。
- dynamic instructions。
- history hydrate/strip。
- ConversationRunner 无工具路径。
- PydanticAI event -> RuntimeEvent。
- success/failure/cancel persistence。

新增建议测试：

```text
tests/test_conversation_runner.py
tests/test_runner_streaming.py
tests/test_runner_cancellation.py
tests/test_runner_multimodal.py
```

必须覆盖：

- text delta 顺序。
- final history 保存一次。
- provider failure durable failure state。
- cancel partial stream 后可继续新 turn。
- one owner failure 不影响 second owner。
- historical image rehydrate。
- non-vision skip。
- system/soul/memory instructions 顺序。

Exit criteria：

- 新 runner 无工具路径全部通过。
- 旧 Gateway 仍未切换或只在 isolated test app 使用新 runner。

### Phase 5：Coding Toolsets 与 subprocess

目标：迁移核心 coding agent 能力。

顺序：

1. read/list/search。
2. create/overwrite/edit。
3. attachment read/copy/download。
4. shell/new_shell/run_command。
5. skills/resource/script。

新增建议测试：

```text
tests/test_pydantic_workspace_tools.py
tests/test_async_shell.py
tests/test_tool_permissions.py
tests/test_skill_toolset.py
```

必须覆盖：

- typed schema/validation。
- traversal/absolute/symlink escape。
- atomic write rollback。
- sequential multi-tool order。
- permission modes/rules。
- cancel shell command。
- timeout shell command。
- descendant process cleanup。
- cwd/env persistence。
- output truncation。
- skill approval/explicit skill。
- cancellation 期间不继续下一 tool。

Exit criteria：

- 核心 Session coding path 不依赖旧 ToolRegistry/ToolExecutor。
- subprocess tests 无 zombie process。

### Phase 6：Integrations、MCP、Workflow、Scheduler

目标：迁移所有非核心能力。

新增/更新测试：

- Canvas AsyncClient MockTransport。
- Shuiyuan AsyncClient MockTransport。
- external write no automatic retry。
- MCP stdio fake Python server。
- MCP HTTP ASGI/fake server。
- DeepSearch cancellation/budget/concurrency。
- Scheduler queued owner behavior。

必须验证：

- optional integration config 缺失不阻止 backend。
- 一个 integration 初始化失败不影响普通 Chat。
- MCP subprocess shutdown。
- workflow abort 后不再发新 HTTP request。
- Chat/Session capability boundary。

Exit criteria：

- 所有 41 个旧 Tool 对应能力已迁移、明确删除或有书面理由。
- 没有 MCP sync/async bridge。

### Phase 7：Gateway 与 React 切换

目标：Web 主路径完全使用新 runner。

实施：

- FastAPI lifespan。
- async `/chat`。
- async `/chat/stream`。
- SSE mapper。
- abort/disconnect。
- Session/Chat routers -> repository/run registry。
- React per-owner AbortController。

新增/更新测试：

```text
tests/test_gateway_pydantic_backend.py
tests/test_gateway_sse_contract.py
tests/test_gateway_disconnect.py
tests/webgui_lib.test.mjs
```

必须覆盖：

- `/chat` 不阻塞 `/health`。
- A/B owner 同时 streaming。
- abort A 不影响 B。
- delete/model switch running owner -> 409。
- real disconnect cancels backend。
- owner switch 不 cancel background fetch。
- approval/ask round-trip。
- frontend abort controller key 隔离。

Exit criteria：

- Web 不再调用 AgentRuntime。
- Gateway 不再创建 per-run thread。
- frontend bundle/source sync。

### Phase 8：CLI、Pet、Feishu 切换并删除 legacy

目标：所有入口统一，新旧 runtime 不再并存。

切换：

- CLI。
- Pet。
- Feishu。
- Scheduler 最终 wiring。
- `app/runtime/__init__.py` 改为清晰 lifespan/container wiring，删除 getter soup。

然后删除：

```text
agent/runtime/AgentRuntime.py
agent/runtime/Messages.py
agent/runtime/Conversation.py
agent/runtime/ChatResponse.py
agent/runtime/StreamEvents.py（若已被新 Events 完全替代）
agent/runtime/CapabilityPolicy.py
agent/providers/LLMClient.py
agent/providers/ProviderAdapter.py
agent/providers/OpenAIAdapter.py
agent/providers/AnthropicAdapter.py
agent/tools/Tool.py
agent/tools/ToolDefinition.py
agent/tools/ToolCall.py
agent/tools/ToolResult.py
agent/tools/ToolRegistry.py
agent/tools/ToolExecutor.py
agent/integrations/mcp/MCPClient.py
agent/integrations/mcp/MCPToolAdapter.py
agent/sessions/SessionStore.py
agent/chats/ChatStore.py
旧 SessionManager/ChatManager 中已被 repository 取代的部分
旧 ApprovalStore/AskStore 轮询实现
```

删除前必须 `rg` 确认没有生产 import；测试 fake 不应成为保留生产模块的理由，应迁移测试。

Exit criteria：

- `rg` 找不到 legacy runtime/provider/tool protocol import。
- 所有入口启动测试通过。
- 没有 permanent legacy feature flag。

### Phase 9：Hardening、文档与最终验收

实施：

- README 新架构/安装/单 worker 约束。
- SQLite migration/backup/rollback 文档。
- permissions、runtime config 更新。
- architecture docs 更新。
- 删除 stale prompt 中声称旧 AgentRuntime 是当前架构的内容，或标记历史。
- 检查日志无 secret。
- 压力与 soak test。

Exit criteria：见第 22 节。

## 20. 测试设计规范

### 20.1 默认不访问真实网络

- PydanticAI 使用 `TestModel`、`FunctionModel` 或官方 test model。
- HTTPX 使用 `MockTransport`。
- Provider SDK 使用 mock transport/client。
- MCP 使用本地最小 Python fake server。
- 所有真实 provider 测试标记为 manual smoke，不进默认 suite。

### 20.2 Async tests

优先使用标准库：

```python
unittest.IsolatedAsyncioTestCase
asyncio.Event
asyncio.Barrier（若目标 Python 可用）
```

不要为了 async tests 新增 `pytest-asyncio`，除非标准库确实无法覆盖。

### 20.3 并发测试方法

禁止通过 `sleep(1)` 猜时序。使用：

- started Event
- release Event
- counter + lock
- barrier
- controlled model/tool Future

断言同时进入时使用 active counter/max_active，而不是只比较总耗时。

### 20.4 Cancellation tests

每类至少测试：

1. cancel before model starts。
2. cancel while model streaming。
3. cancel while async tool awaits。
4. cancel while approval waits。
5. cancel while ask_user waits。
6. cancel while subprocess runs。
7. cancel after tool completes、下一 model request 前。
8. repeated abort。
9. abort then immediate next turn。
10. abort A while B continues。

断言：

- active run removed。
- lock released。
- interaction resolved/abandoned。
- process exited。
- history serializable/provider-safe。
- next run succeeds。

### 20.5 Persistence failure injection

测试：

- disk/database busy。
- CAS conflict。
- malformed history JSON。
- transaction exception rollback。
- migration half-failure/retry。
- startup finds `running` run from previous crash。

不得通过 monkeypatch 掉所有真实 SQL；至少有 temp SQLite integration tests。

### 20.6 SSE contract tests

逐帧验证：

- 每帧以 `data:` 开头并以空行结束。
- UTF-8/中文正确。
- partial final frame 正确解析。
- text/tool/result/done 顺序。
- error frame 不泄漏 secret。
- disconnect 触发 backend cancellation。
- unknown PydanticAI event 不使 stream 崩溃。

### 20.7 Tool security tests

- `../` traversal。
- absolute path。
- symlink parent escape。
- path replacement race 能力范围内的防护。
- shell cwd escape。
- command timeout。
- output flood。
- external write confirmation。
- forged approval/history 不授权。
- Chat forged forbidden tool 不执行。

### 20.8 重复运行

race-sensitive tests 应提供重复命令，例如：

```bash
for i in $(seq 1 50); do
  python -m unittest tests.test_run_registry tests.test_workspace_leases || exit 1
done
```

Windows CI 使用等价 PowerShell loop。

## 21. 测试命令与门禁

### 21.1 每次小修改

```bash
python -m unittest <受影响测试模块> -v
python -m compileall -q <受影响目录>
git diff --check
```

### 21.2 每个 Phase

```bash
python -m unittest discover -s tests -v
python -m compileall -q agent app gateway tests
npm run test:webgui
npm run check:webgui
git diff --check
git status --short
```

只有修改 React source 时才需要重新构建现有 frontend bundle：

```bash
npm run build:webgui
npm run test:webgui
npm run check:webgui
```

这不代表引入 Node backend；只是仓库已有 React 构建流程。

### 21.3 Manual provider smoke

默认 suite 全绿后，使用用户本地 config 手动验证：

OpenAI-compatible：

- 普通 text。
- text streaming。
- tool call。
- multi-tool sequential。
- vision。
- reasoning effort。
- abort during stream。

Anthropic：

- 普通 text。
- streaming。
- tool use/result pairing。
- thinking budget。
- vision。
- abort during stream。

Smoke test 不打印 API key，不将真实 config/data 加入 Git。

### 21.4 Soak test

最终至少运行：

- 20 个不同 Chat 并发短 run。
- 10 个不同 workspace Session 并发 run。
- 5 个同 workspace Session，确认 max active workspace run = 1。
- 连续 100 次创建/stream/abort/下一 turn。
- approval/ask timeout 与 abort 混合。
- backend shutdown 时有 active model/tool/subprocess。

记录：

- task/thread/process 数是否持续增长。
- SQLite lock/busy error。
- event loop responsiveness。
- orphan interaction/run。

## 22. 最终验收标准

### 22.1 架构

- PydanticAI 是唯一 Agent Loop。
- OpenAI/Anthropic provider serialization 不再由项目维护。
- Tool 参数 schema/validation 不再由项目手写。
- MCP 不再使用自研 client bridge。
- FastAPI request path 全异步，无 per-run daemon thread。
- PydanticAI 内部对象未暴露 frontend。

### 22.2 正确性

- 不同 owner 并行。
- 同 owner 一致。
- 同 workspace Session 串行。
- 不使用全局 run lock。
- cancellation 传播到 model、Agent、async tool 和 subprocess。
- failure isolation。
- approval/ask 无轮询线程。
- Session/Chat metadata/history 无 lost update。
- running owner 不能被删除或切换 model。

### 22.3 功能

- React UI streaming 正常。
- CLI/Pet/Feishu/Scheduler 正常。
- file/search/shell/Git CLI 能力保留。
- Skills、attachments、memory、Canvas、Shuiyuan、MCP、workflow 保留。
- provider/model 配置兼容。
- multimodal 输入保留。

### 22.4 数据

- 旧 Session/Chat JSON 可迁移。
- 原文件保留。
- SQLite restart round-trip。
- history provider-safe。
- attachment bytes 不进入 DB history。
- migration/rollback 文档完整。

### 22.5 删除

- 旧 AgentRuntime 已删除。
- 旧 Messages/Conversation/ChatResponse 已删除。
- 旧 ProviderAdapter/LLMClient 已删除。
- 旧 Tool protocol/registry/executor 已删除。
- 旧 MCP client/adapter 已删除。
- 不存在永久 compatibility wrapper。

### 22.6 测试

- Python full suite 通过。
- compileall 通过。
- Web tests/check 通过。
- concurrency/cancellation repeat tests 通过。
- manual OpenAI-compatible/Anthropic smoke 结果已记录。
- soak test 无明显资源泄漏。

## 23. 回滚方案

在 Phase 7 切换 Web 主路径之前：

- 新代码尚未成为默认入口，可直接回退当前 Phase 修改。
- SQLite migration 不修改旧 JSON。

在 Phase 7 之后：

- 保留旧 JSON 只读备份。
- 提供 SQLite -> export JSON 的诊断工具，但不要让 runtime 恢复双写。
- 回滚代码时使用迁移前 JSON，不尝试让旧 runtime 读取新 PydanticAI history。
- 不自动删除 `data/sjtuclaw.db`。

任何数据库 schema migration：

- 使用 schema version。
- 向前 migration 有独立测试。
- 在无法安全 downgrade 时明确说明，而不是伪造 reverse migration。

## 24. 每阶段汇报模板

编码模型每完成一个 Phase，按以下格式汇报：

```text
Phase N 完成情况

实现：
- ...

删除：
- ...

兼容性：
- ...

测试：
- command -> result

未解决风险：
- ...

下一阶段：
- ...
```

如果测试失败，不得把 Phase 标记为完成。必须保留失败证据，并继续修复当前阶段；只有遇到真实产品决策或外部凭据/服务阻塞时才向用户询问。
