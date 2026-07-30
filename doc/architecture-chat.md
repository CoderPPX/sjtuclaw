# Chat 架构

## 定位

`Chat` 是与 `Session` 平级的持久化对话域。

- `Session`：必须绑定不可变 workspace，支持完整工具、skills 和 scheduler。
- `Chat`：没有 workspace，只支持对话、附件和 Shuiyuan 工具。

`Chat` 不继承 `Session`，因此不能通过给 Session 留空 workspace 的方式绕过现有不变量。

## 组件

```text
WebGUI / Pet
      │
      ├── /chats CRUD
      ├── /chat[/stream] context_type=chat
      └── /attachments?chat_id=...
                    │
               AgentRuntime
          runChat / runChatStream
                    │
       ┌────────────┴────────────┐
       │                         │
 ChatManager / ChatStore    Chat tool policy
 data/chats/<id>.json       attachment + Shuiyuan
```

`ContextBuilder`、`CompactionManager`、`Conversation` 和附件服务由 Chat 与 Session 共享；workspace bind、skill 加载、shell 和 scheduler 只存在于 Session 路径。

## 工具隔离

Chat 的允许集合定义在 `AgentRuntime.CHAT_ALLOWED_TOOL_NAMES`：

- `read_attachment`
- 所有当前 Shuiyuan 查询与写入工具

隔离有两层：

1. 传给模型的工具定义经过白名单过滤；
2. `_executeWithApproval` 在审批与执行之前再次验证白名单。

第二层防止伪造的 `read_file`、`create_file`、`edit_file`、`run_command` 或 skill tool call 绕过模型输入层。Shuiyuan 写工具仍按原 safety level 进入 `ApprovalManager`。

## 附件所有权

附件物理存储继续以 owner ID 分区。Gateway 要求 `session_id` 与 `chat_id` 恰好提供一个，再把该 ID 交给现有 `AttachmentIndex`。因此 Chat 和 Session 可以复用上传、读取、图片 hydration、生成图片持久化与文档预览，不需要 workspace。

## Pet

Pet 保存 `data/pet_chat.json`，调用 `runChatStream`，不再创建 `data/pet_workspace`。Pet 由此自动失去文件、workspace、shell 和 skill 能力。

## Web UI

WebGUI 使用 Chat/Session 双模式：

- Chat 创建只输入标题；
- Session 创建仍要求选择有效 workspace；
- Chat 模式隐藏 skills、slash commands 和 tasks；
- 两种模式都保留附件与审批 UI；
- Chat 顶栏明确显示 `Shuiyuan + attachments` 权限边界。
