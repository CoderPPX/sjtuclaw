# 优先清理旧 Runtime：实施方案

日期：2026-10-14。状态：已按用户后续授权执行；下面保留原始分批方案作为记录。当前结果以 architecture-current.md 为准。沿用用户约束：不使用 graphify，优先 WebGUI 和 agent 核心，CLI 已删除；pet/feishu 源码保留但无须兼容检查；其他生产链已统一为原生 runtime，网页仅要求 PC 浏览器。

## 目标与范围

只保留一个对话执行链：WebGUI/Gateway/Scheduler → PydanticConversationRunner → native PydanticAI tools/providers → repository。移除旧 Agent loop 及仅服务它的工具、provider、接口 fallback 和测试支架。

本次不同时推进 Chat Harness 改造、权限模式重新设计、上下文压缩重写或全项目目录重排。否则难以区分清理造成的回归和新语义变化。

## 已确认的结构依赖

- `app/runtime/__init__.py` 构建 Pydantic runner，辅助模型调用使用 `PydanticCatalogClient`；`buildGatewayApp` 的 `agent_runtime` 是保留的兼容参数。
- `agent/scheduler/SchedulerManager.py` 仍接受 `agent_runtime` 并保留旧无人值守执行分支；生产 bootstrap 传 `None` 和真实 conversation runner。
- `app/runtime/commands/CompactCommands.py` 仍保留 `agent_runtime.compactOwner` fallback。
- `gateway/GatewayServer.py` 仍传递旧 runtime 参数给关联 router，需跟踪各 router 的实际职责后缩减签名。
- `agent/runtime/CapabilityPolicy.py` 依赖旧 `ToolDefinition`，从当前直接导入看由旧 AgentRuntime 使用；删除前还需确认动态导入、包导出及测试调用。
- `ApprovalManager` 的规则列表被生产 `PermissionPolicy` 使用；Gateway 审批/问答路由同时读取 legacy managers 与 live broker，不能立即整包删除。
- `Messages`、旧 `Conversation` 与 history codec 仍连接 ContextBuilder、Summarizer、manager 和生产 runner；它们目前是活跃兼容视图，不能随 AgentRuntime 一并删除。
- `SessionStore`/`ChatStore` 仍被 manager、router 错误处理和迁移相关测试引用。停止旧运行不等于停止旧数据导入。
- `app/desktop` 仍被 Qt WebGUI 使用；deprecated pet 不意味着公共 desktop 层 deprecated。

以上为静态依赖定位，不是运行正确性审计或完整动态可达性证明。

## 第一批：切断旧执行入口

1. `SchedulerManager` 改为要求 conversation runner，删除 `_agent_runtime` 与旧执行分支，保留现有触发认领、事件循环绑定、排队、运行记录与写回逻辑。
2. `/compact` 只通过生产 runner 执行，移除 `agent_runtime` fallback；CompactionManager 仍是共享算法，不删除。
3. 清理 `createGatewayApp`、`buildGatewayApp` 及关联 router 的旧参数，同步更新调用者和 fixture；不更改公开 HTTP 路径、SSE 事件或响应语义。
4. 对生产必需的 Pydantic runner 移除用于旧环境的 optional-import/fallback，缺依赖给出明确启动失败。不要把仍然合法的“可选 integration”变成必需项。
5. deprecated 入口不为了继续运行而恢复旧链路；如果它们影响测试导入或接受已移除接口，同一批移除对应入口测试/旧适配点。完整删除这些入口目录可以随后进行。

验收：生产组装、Gateway、Scheduler、command handler 均无旧 runtime 参数或执行分支；现有 WebGUI 请求、后台任务、压缩仍调用同一 runner。

## 第二批：删除旧执行链的依赖闭包

以下是明确候选；实施时以“活跃调用者已经迁移、动态引用及导出也已清除”为删除条件。

| 类别 | 候选文件 |
|---|---|
| 旧 Agent loop | `agent/runtime/AgentRuntime.py` |
| 旧 provider 调用/适配 | `agent/providers/LLMClient.py`、`ProviderAdapter.py`、`OpenAIAdapter.py`、`AnthropicAdapter.py` |
| 旧 provider response | `agent/runtime/ChatResponse.py`；与 `gateway/GatewaySchemas.py` 的同名 HTTP DTO 不同 |
| 旧工具执行框架 | `agent/tools/Tool.py`、`ToolCall.py`、`ToolResult.py`、`ToolDefinition.py`、`ToolRegistry.py`、`ToolExecutor.py` |
| 旧能力过滤 | `agent/runtime/CapabilityPolicy.py`；仅在确认不被活跃能力策略复用后删除 |
| 旧 workspace/shell 工具 | `agent/tools/WorkspaceTools.py`，含重复的 ShellManager；保留生产 `agent/shell/ShellManager.py` 与 `AsyncWorkspaceToolset.py` |
| 旧 Skill/交互/workflow wrappers | `agent/tools/SkillTools.py`、`SkillResourceTools.py`、`AskUserTool.py`、`WorkflowTools.py` |
| 旧 integration wrappers | `agent/integrations/canvas/CanvasTools.py`、`agent/integrations/shuiyuan/ExtractShuiyuanImagesTool.py`；保留 clients 和 async toolsets |

删除前核对旧工具里是否仍存在生产 async 路径需要但尚无等价实现的能力，例如文档读取、搜索边界、图片 provenance。若存在差异，记录到待确认语义中；不要为了删文件暗中改变当前产品承诺，也不要把旧实现所有功能自动列为新需求。

`LLMError` 的活跃来源为 `agent/providers/Errors.py`；把测试从旧 `LLMClient` 的转出口改成此独立类型。保留 `ModelCatalog`、`PydanticModelFactory`、`PydanticCatalogClient`、`AuxiliaryTypes`、`ProxyEnvironment`。

验收：活跃代码无旧闭包导入，包导出无失效符号，生产代码只保留一套工具调用和 provider 执行实现。

## 第三批：收缩审批/问答兼容桥

这是后续独立变更，不阻塞先删除旧 AgentRuntime。

- 将权限规则读写/持久化从旧 ApprovalManager 生命周期中拆成明确规则服务，生产 PermissionPolicy 继续共享规则与 timeout 配置。
- live question/approval 使用 InteractionBroker；run 与决议历史使用 repository。明确历史展示、过期与重启行为后，再移除 manager 的 JSON polling/input() 分支。
- 更新 `/approvals`、`/asks`、`/permissions`、owner 删除清理和命令执行，防止拆服务后 Always allow、拒绝原因、无人值守和取消失效。
- 最后评估删除 `ApprovalRequest/ApprovalStore/AskRequest/AskStore/AskManager` 等旧实体；不是看到 legacy 名称就整包删。

依赖 semantics 的 Q3/Q7/Q11 决议；此阶段不能擅自改变 rule scope 或审批优先级。

## 暂时保留的共享/迁移层

`agent/runtime/Messages.py`、`Conversation.py`、`HistoryCodec.py`、Context/Summary/Compaction、Session/Chat managers、JSON 迁移读取、memory、attachments、scheduler stores、SkillUsageTracker、Workflow、所有 production async toolsets 与集成 clients。

native history canonicalization 可以另开后续重构：先消除 production legacy round-trip，再判断消息视图类型哪些可删；和移除旧 Agent loop 分开交付。JSON 旧数据保留读取迁移能力，禁止清理用户 `data/`、配置、工作区文件或数据库。

## 测试与文档处理

测试按验证对象处理，不按文件名批量删除。

- 仅断言旧 AgentRuntime/provider adapter/ToolExecutor 的测试可删除；其权限、取消、图像、工具配对等领域断言若对生产仍有效，应迁移到 Pydantic runner/async tools/repository 测试。
- 混合测试文件（例如 Canvas、multimodal、vision、Chat、approval-mode）拆掉旧实现部分，保留 client、model capability、持久化和 Gateway 的有效覆盖。
- CLI/pet/feishu 专属测试随对应 deprecated 清理移除；desktop tray、WebGUI 与共享服务测试保留。
- 不通过 skip、大范围 mock 或删掉有效领域断言让测试表面通过。
- 更新 README 启动/架构说明与活跃文档，历史 Step 文档标为历史，避免继续指导开发使用旧 runtime。
- 更新 `node_modules/semantics.md` 的实体状态与清单：已删除实体标明清理/归档，新职责替代关系明确；不要悄悄改动未确认的语义选择。

## 验证与分批交付

建议三个可独立回滚的提交：①切断旧入口；②删除旧执行闭包并迁移测试；③审批/问答桥（语义确认后）。如第一批需要与 deprecated 入口少量清理联动，在提交说明列清范围。

每批先跑受影响测试。第二批完成后执行项目现有 Python unittest、compileall 和前端 lib 测试/已有 bundle 一致性检查；未改 JSX 时不为清理重建无关 bundle。检查 production imports、残留旧符号、包导出、动态引用与文档引用。

关键验证场景：普通 Session/Chat SSE、同 owner/workspace 互斥、停止及待交互取消、审批拒绝/规则更新、附件图片与历史 round-trip、定时任务同事件循环执行及唯一写回、手动压缩、旧 JSON 幂等迁移和 tombstone。测试使用临时目录与模拟 provider，不触碰真实凭据、网络 API 或用户历史。

完成定义：运行路径只剩 Pydantic runner，旧框架依赖闭包消失，活跃功能领域断言仍被覆盖；保留的兼容代码都有具体调用者与职责，而不是继续维持两套运行系统。

## 实际实施范围

已删除 CLI、旧 AgentRuntime、旧 Tool/provider 框架及 wrappers；已更新历史/上下文/压缩、会话服务、权限/交互、Gateway、Scheduler、PC WebGUI、bootstrap 和测试。pet/feishu 文件保留，未做新接口适配。旧数据导入独立保留，运行期没有 JSON/store/current-owner fallback。新语义清单位于 node_modules/semantics.md，旧清单保留为同目录 semantics-before-native-cleanup.md。
