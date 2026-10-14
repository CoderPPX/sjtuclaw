# 当前核心架构（2026-10-14）

支持 PC 浏览器与 Qt WebGUI。CLI 已移除；pet/feishu 源码保留，不提供新版接口兼容性保证，不检查它们的运行兼容性。移动端不属于验收范围。

## 单一执行与数据链

`PC WebGUI → Gateway → PydanticConversationRunner → PydanticAI native models/toolsets → SQLite repository`。

Scheduler 与手动压缩使用同一 runner/owner/workspace 互斥边界。调度器在 FastAPI lifespan 中绑定事件循环、启动/停止，不保留同步 AgentRuntime 或额外 standalone loop。

`ConversationRecord` 包含 typed owner、固定 workspace、模型/审批选择、完整原生 history、summary、原生消息索引的 compacted_up_to、已展示附件与 Skill usage。`ConversationService` 直接操作 repository，没有 legacy JSON 写入、对象缓存或 global current owner。当前浏览对象由前端明确选择。

`HistoryCodec` 序列化原生 provider messages，单向生成文本/工具/图片/错误 UI 卡片。未显示的能力加载/可见性/provider metadata 仍保留在原生 history。错误用 metadata 标记，不用文本 sentinel。持久化前不会把原生 history 转成旧消息类。

## 上下文、模型和并发

ContextBuilder 生成原生 scaffold/未压缩 history 视图。工具结果预算只修改请求副本；摘要只推进完整用户 turn 的游标，完整历史保留。自动压缩与手动压缩复用 CompactionManager。

每次运行绑定一次 model catalog context；后续工具、视觉判断和辅助请求使用该请求快照。tools/vision 声明分别控制能力暴露和图片输入。原生 RunUsage 跨 deferred 续跑累积，避免审批后重置预算。

同一 owner 与同一 Session workspace 串行，不同 owner/workspace 可并发。版本冲突仅可合并没有改变历史的 metadata 更新；不覆盖另一进程产生的新历史。最终 done 事件在历史成功保存之后发出。

## 权限与交互

`PermissionPolicy` 做执行决定，`PermissionRules` 管理模式和 allow/deny 规则（持久化成功后才发布新规则）。外部写、workspace 写与 shell 继续保留既有策略，不借清理改变 rule scope/审批优先级。

`InteractionBroker` 的 pending 项绑定 owner_type、owner_id、run_id、tool_call_id；Gateway 只回答相应类型、仍在 pending 的项目。问题答案校验 options/allow_chat，重复提交不再次执行。repository 记录问题、审批、决议和运行终态；run 结束清理未完成 interaction，不再使用 JSON polling/input() transport。

旧 Tool、ToolRegistry、ToolExecutor、同步 provider adapters 与重复 ShellManager 已删除。原子能力由 async native toolsets 提供，集成客户端保留；Skill script 执行独立经过 shell 授权。

## 保留数据的迁移

`LegacyMigration` 只处理历史文件与 schema v1 数据，不作为执行 fallback。旧 JSON 消息导入原生 history，压缩游标按原生消息映射并向完整 turn 边界取整；原文件不删除。schema v1 SQLite 的旧游标与错误 sentinel 原子升级到 v2，重复初始化不重复转换。tombstone 防止已删除会话被旧文件重新导入。

## 验证与历史测试

删除针对已移除实现的测试/CLI 测试；混合测试保留仍有效的集成客户端、配置、协议和算法断言。新 native suites 覆盖实际 runner、history、压缩、迁移、权限规则、交互、并发、CRUD 与 SSE；完整 bootstrap 也以临时配置和模拟模型验证。retained pet/feishu 测试位于 tests/deprecated。

`scripts/test-backend.py` 隔离工作目录，复制版本化示例/Skill/prompt 资源，并向子进程传递项目 import 路径，避免测试读写真实 config/data。

PC 浏览器验证使用本机 Chromium、模拟模型与临时 localhost fixture，覆盖 Chat/Session、刷新持久化、权限、任务与设置以及 1024/1440/1920 宽度。外部服务凭据和真实 API 不参与该验证。

历史 Step 设计文档继续保留为演进记录，不能作为当前内部 API 的使用指南。

## 本次验收结果

支持范围内的 backend suite：565 passed，另有 10 个 subtest passed；包含完整 bootstrap 与 native settings 保存验证。现有前端 JS 测试、生成 bundle 一致性检查、Python compileall 和 git diff --check 均通过。PC Chromium 在 1024/1440/1920 宽度完成 Chat/Session、刷新、重命名、权限、任务、provider/runtime 设置保存流程，没有 pageerror。

静态导入检查覆盖 185 个活跃 Python 源文件：没有引用已移除的 45 个生产模块。pet/feishu 源码未改动，兼容性未适配/检查；移动端未测试。测试删除/迁移的依据是已移除的执行实现，当前断言在 native suites、保留的客户端/协议/配置套件中验证，而不是跳过失败测试。

旧 max_tool_calls_per_turn 退出配置与 UI；当前显示 max_tool_calls_per_run。未显示的高级预算参数在设置保存时保留，配置错误在写入前拒绝。模型/预算按 run 快照使用，新的设置在后续 run 生效。
