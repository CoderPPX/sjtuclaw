# SJTUClaw 项目执行说明

## 当前支持范围

- 核心是 PydanticAI 原生 runtime 与 PC WebGUI/WebServer。
- CLI 已移除，不重新引入 Textual 入口或旧 AgentRuntime。
- pet/feishu 保留源码，不要求适配或验证核心接口兼容性。
- Qt WebGUI 所需的公共 desktop、托盘、登录捕获仍属于活跃代码。
- 移动端不属于兼容性验收范围。

## 架构边界

- 唯一对话执行入口：`agent/runtime/ConversationRunner.py`。
- 会话真相：`ConversationRecord` 与 SQLite `ConversationRepository`；使用 `ConversationService` 做生命周期操作，没有进程全局 current owner。
- 原生 PydanticAI history 不经过 UI DTO 往返。`HistoryCodec` 只做原生序列化与单向 UI 投影。
- `LegacyMigration` 是历史数据导入/升级模块，不是运行期 fallback，不引入旧消息类。
- 权限：`PermissionPolicy` 纯判断；`PermissionRules` 存取规则；`InteractionBroker` 管理异步等待；repository 记录 run/interaction。
- 工具使用 async native toolsets，集成 clients 处理外部协议，不保留另一套 ToolRegistry/ToolExecutor。
- scheduler 与 Gateway 使用同一个 backend event loop；不为旧入口保留同步执行或 standalone-loop 分支。

## 实现规范

完整类型注解；类名 PascalCase，公开方法沿现有 camelCase 风格；Pydantic 数据字段 snake_case。模块职责明确，避免循环依赖。不要硬编码凭据，不将真实 config/data 或工作区文件提交到 Git。

可选 integration 配置缺失时禁用自身；配置存在但无效时给出明确错误。system prompt 随代码版本化，用户人格为 config/soul.md。

清理时保留用户数据。迁移幂等、尊重 tombstone、保持完整 provider-safe turn；历史 JSON 文件只读导入，禁止在清理代码时删除数据库/历史/附件。

## 验证

```bash
python scripts/test-backend.py -q
python -m compileall -q agent gateway app/runtime app/webgui app/webserver tests
node --test tests/webgui_lib.test.mjs
bash scripts/check-webgui-bundle.sh
git diff --check
```

修改 JSX 或 JS 源码后重新构建前端。测试只使用临时配置/数据库和模拟模型，避免触碰真实用户数据或外部 API。pet/feishu 兼容测试保留在 tests/deprecated，排除在当前支持范围之外。

历史 Step 文档/API 参考是演进记录；当前架构以 README、doc/architecture-current.md、源码和用户最新指令为准。工具使用遵循用户要求；本次清理不使用 graphify。
