# Integration、Capability 与 Workflow 架构演进方案

本文是 SJTUClaw 从“扁平 Tool + Prompt Skill”演进为可扩展 Agent Runtime 的实施方案。首个目标是让 `shuiyuan-deepsearch` 获得可靠的多阶段研究能力，同时不破坏现有 Session、Chat、CLI、Web、飞书、Canvas 和 MCP 接口。

## 1. 目标与非目标

### 目标

- Integration 负责外部系统连接、认证和原子操作。
- Tool 负责向 LLM 暴露原子能力，并声明 capability、作用域和副作用。
- Skill 负责触发条件、领域规则、输出格式和资源依赖。
- Workflow 负责多阶段任务、预算、并发、重试、checkpoint、abort 和事件。
- Runtime 负责 owner、上下文、审批、持久化和统一运行生命周期。
- CLI、Web、飞书和桌宠只消费统一的运行事件，不了解具体 Integration 实现。
- 新增 Canvas、MCP 或其他集成时，只需实现注册协议，不再修改 Runtime 的大型条件分支。

### 非目标

- 不重写现有 AgentRuntime 的普通对话循环。
- 不复制 Chrome extension 的 Service Worker、浏览器存储或 LLM 客户端。
- 不为 Shuiyuan 单独创建一次性 `ShuiyuanDeepSearchService`；使用通用 WorkflowRunner。
- 不把所有 Skill 和 Integration 物理合并到同一个目录。

## 2. 当前问题

- `app/runtime/__init__.py` 直接硬编码 Shuiyuan、Canvas、MCP 的配置和 Tool 注册。
- `AgentRuntime.CHAT_ALLOWED_TOOL_NAMES` 按工具名维护 Chat 白名单，Integration 增加工具时容易漏改。
- `ToolDefinition` 只有 `read_only/write/shell` 三档安全级别，无法表达 `shuiyuan.read`、`workspace.write` 等细粒度权限。
- `SkillLoader` 可以扫描和加载 Skill，但没有 Integration 依赖、Capability 请求或资源依赖解析。
- 普通 Agent loop 按顺序执行一个 LLM 返回的 Tool batch，不适合 DeepSearch 的 fan-out/fan-in。
- 工具结果直接进入会话上下文，深度研究容易导致上下文膨胀。
- 统一的 abort、进度、持久化和恢复能力目前属于普通 AgentRuntime，而不是独立的 Run 生命周期。

## 3. 目标分层

```text
Surface: CLI / Web / Feishu / Pet / Scheduler
                         │
RunCoordinator: owner、abort、事件、持久化、权限快照
          ┌──────────────┴──────────────┐
AgentRuntime                         WorkflowRunner
普通多轮对话、工具循环                 多阶段、受预算约束的任务
          │                                  │
CapabilityPolicy ───── ToolRegistry ───── IntegrationRegistry
          │                                  │
SkillRegistry / SkillDependencyResolver      Shuiyuan / Canvas / MCP
```

### 3.1 Integration

每个 Integration 提供一个 manifest：

```python
IntegrationManifest(
    name="shuiyuan",
    config_loader=loadShuiyuanConfig,
    tool_factories=(...),
    resource_providers=(...),
    capabilities={"shuiyuan.read", "shuiyuan.write"},
)
```

Integration 内部保留 `Client`、配置和 API 细节；Runtime 只依赖 manifest 和注册协议。

### 3.2 Capability

ToolDefinition 在兼容现有 `safety_level` 的基础上增加：

```python
capabilities={"shuiyuan.read"}
contexts={"session", "chat"}
side_effects="none"
integration="shuiyuan"
```

最终工具暴露集合由以下交集决定：

```text
owner context ∩ workflow requested capabilities ∩ approval policy
```

因此 Chat、Session、Scheduler 和 DeepSearch 可以使用不同工具集合，且不再依赖工具名硬编码。

### 3.3 Skill

Skill 元数据支持：

```yaml
requires_integrations:
  - shuiyuan
requires_capabilities:
  - shuiyuan.read
optional_resources:
  - shuiyuan:references/culture-guide.md
workflow: shuiyuan_deepsearch
```

普通 Skill 仍然只注入 Prompt；声明 `workflow` 的 Skill 交给 WorkflowRegistry 执行。

### 3.4 Workflow

Workflow 是带状态和预算的通用任务定义：

```text
plan → execute → reduce → validate → synthesize
```

每个 Workflow 必须声明：

- `workflow_id`
- 输入和输出 schema
- capability 范围
- 每阶段最大调用数、最大并发数、超时和重试次数
- 是否允许写操作
- checkpoint 和恢复策略

## 4. Shuiyuan DeepSearch 目标流程

```text
用户问题
  ↓
规划 3～5 个搜索角度
  ↓
限并发搜索（只调用 shuiyuan.read）
  ↓
topic_id / post_id 去重
  ↓
读取关键主题和帖子
  ↓
证据归约，丢弃重复摘要
  ↓
检查信息缺口
  ↓
最多一次补搜
  ↓
输出带真实 URL 的报告
```

研究证据保存到 RunStore，而不是无限追加到普通会话消息。会话只保留用户问题、阶段摘要和最终报告。

DeepSearch 使用 `ShuiyuanClient` 的现有只读能力，不复制 Chrome extension 的 API、认证和图片缓存实现。

## 5. RunContext 与事件

每次普通对话或 Workflow 运行都产生独立 RunContext：

```python
RunContext(
    run_id="...",
    owner_id="...",
    owner_type="session|chat",
    workflow_id=None,
    capabilities=frozenset(),
    abort_event=...,
    budget=...,
    event_sink=...,
)
```

统一事件类型：

```text
run.started
run.phase
run.tool_started
run.tool_finished
run.progress
run.completed
run.failed
run.aborted
```

CLI 和 Web 只负责展示事件；Web 可以把连续工具事件折叠，CLI 可以显示当前阶段和完成度。

## 6. 配置边界

```text
config/runtime.json
  通用上下文压缩、工具结果预算、普通 Agent batch 上限、shell

config/shuiyuan.json
  Shuiyuan site、API Key 和认证配置

config/workflows/shuiyuan-deepsearch.json
  查询数、主题数、并发数、读取长度、补搜次数和超时
```

缺少 `runtime.json` 时使用安全默认值；Integration 配置缺失时只禁用该 Integration，不阻止其他 Runtime 启动。

## 7. 分阶段实施

### Phase 1：Capability 和策略过滤

- 扩展 `ToolDefinition`，保持旧构造函数兼容。
- 给现有 Workspace、Shuiyuan、Canvas、MCP 工具补充 capability/context 元数据。
- 新增 `CapabilityPolicy`，由 Session、Chat 和 Workflow 计算可见工具。
- 保留旧的 `CHAT_ALLOWED_TOOL_NAMES` 作为兼容回退，验证后删除。

### Phase 2：IntegrationRegistry

- 新增 `IntegrationManifest` 和 `IntegrationRegistry`。
- 迁移 Shuiyuan、Canvas、MCP 的注册逻辑。
- `app/runtime/__init__.py` 只负责加载 registry，不再逐个写 Integration 条件分支。
- 保留当前 `loadShuiyuanConfig()`、`loadCanvasConfig()` 等函数作为 manifest 的实现。

### Phase 3：Skill 依赖和 WorkflowRegistry

- 扩展 Skill 元数据解析，支持 Integration、Capability、resource 和 workflow 字段。
- 新增 `WorkflowRegistry`、`WorkflowSpec` 和 `WorkflowRunner`。
- 普通 Skill 行为不变；声明 workflow 的 Skill 仍可通过 `/skill` 显式运行。

### Phase 4：RunStore、事件和 DeepSearch

- 新增按 owner 隔离的 RunStore 和 RunContext。
- 实现通用阶段执行、限并发、预算、abort、RunStore 持久化和结构化结果。
- 将 `shuiyuan-deepsearch` 接入 `WorkflowRunner`，只请求 `shuiyuan.read`。
- Gateway 增加通用 Run 查询和结构化阶段事件；CLI/Web 复用现有工具调用展示。事件流式 SSE 可在现有 API 上继续增量接入。

### Phase 5：迁移其他 Integration

- Canvas 使用相同 manifest 和 capability 机制。
- MCP 将远程工具映射为 Integration capability。
- 新增 Integration 只添加自己的包和 manifest，不修改 AgentRuntime 核心。

## 7.1 本次已执行内容

- `ToolDefinition` 已兼容增加 `capabilities`、`contexts`、`side_effects`、`integration`；Shuiyuan、Canvas、MCP 旧工具按名称和安全级别自动获得迁移元数据。
- `CapabilityPolicy` 已接入 AgentRuntime 的 Session/Chat 工具定义过滤；旧 `CHAT_ALLOWED_TOOL_NAMES` 保留为兼容回退，现有第三方 Tool 不会突然消失。
- `IntegrationRegistry` 已接管 Shuiyuan、Canvas、MCP 的启用和 Tool 注册回调。
- `SkillLoader` 已解析 Integration、Capability、可选资源和 Workflow 依赖；`shuiyuan-deepsearch` 声明 `shuiyuan.read` 和 `shuiyuan_deepsearch`。
- `WorkflowRegistry`、`WorkflowRunner`、`RunContext`、`RunStore` 和通用 `run_workflow` 工具已实现；Gateway 提供 `/workflows`、`/workflows/run` 和 `/workflows/runs/{run_id}`。
- `shuiyuan_deepsearch` 已实现规划、限额搜索、受控并发读取、去重、缺口补搜、证据归约和报告合成，沿用现有 ShuiyuanClient/LLMClient。
- `config/workflows/shuiyuan-deepsearch.json` 提供可调整的本地预算；代码保留不可突破的安全上限。

当前刻意保留的边界：普通 Agent 工具批次仍顺序执行；Gateway 同时提供一次性结构化结果和 `/workflows/run/stream` SSE；工作流重试和跨进程恢复留作下一步，不影响本次只读 DeepSearch 正确性。

## 7.2 使用和验证

配置 Shuiyuan 后，启动 Gateway 可检查工作流：

```bash
curl http://127.0.0.1:8000/workflows
curl -X POST http://127.0.0.1:8000/workflows/run \
  -H 'content-type: application/json' \
  -d '{"workflow_id":"shuiyuan_deepsearch","owner_id":"<session-id>","input":{"question":"研究问题"}}'
curl http://127.0.0.1:8000/workflows/runs/<run-id>
```

也可以直接在 Session/Chat 中让模型调用 `run_workflow`。未配置 Shuiyuan 时，普通 Runtime 仍启动，但不会注册 Shuiyuan 工具或 DeepSearch workflow。

## 8. 验证要求

- 旧 ToolDefinition、ToolRegistry、SkillRegistry 和 `/skill` 命令测试全部保持通过。
- Chat 不得获得 workspace、shell 或未声明的写工具。
- DeepSearch 无法看到 Shuiyuan 写工具。
- 写工具仍必须经过 ApprovalManager。
- Workflow abort 后不得继续发起新的外部请求。
- 同一 owner 的并发运行必须串行修改会话，但不同 owner 可以并行。
- Integration 配置缺失不能阻止其他 Integration 和普通 Chat 启动。
- 运行完整 unittest、compileall、Web 构建和 `git diff --check`。

## 9. 暂不做的事情

- 不把所有旧文件一次性移动到新目录。
- 不把同步 `ShuiyuanClient` 立即改写为异步客户端；WorkflowRunner 先用受控线程池适配。
- 不在 Skill 脚本中直接处理 API Key 或外部网络请求。
- 不让 Workflow 自己创建第二套 LLMClient；统一使用 Runtime 的 provider。
