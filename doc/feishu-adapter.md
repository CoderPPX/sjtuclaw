# 飞书机器人入口（app.feishu）

> 飞书作为 SJTUClaw 的第四种入口，复用同一套 `AgentRuntime.runChatStream`、Chat 持久化、附件与水源工具。

## 架构

```
飞书用户 @机器人 --(WebSocket 长连接)--> lark.ws.Client (app.feishu, 免公网)
  -> FeishuBot._onMessage(chat_id, msg_type, content)
     -> 图片：FeishuSender.downloadMessageImage -> AttachmentIndex.createAttachment  # M1 多模态
     -> FeishuChatStore.getOrCreate(feishu_chat_id) -> chat_id（持久化、无 workspace）
     -> AgentRuntime.runChatStream(chat_id, text, on_event)
        on_event:
          AssistantDelta -> 累积文本，节流 PATCH 互动卡片（0.8s/次，模拟流式）
          AssistantDone  -> 最终 PATCH 全文
          ToolCall       -> 卡片追加 "🔧 调用工具…"
          ImageEvent     -> 下载附件 bytes -> 上传飞书 -> 发图片消息
```

- **收消息**：`lark.ws.Client` 长连接，无需公网 IP / 内网穿透。
- **发消息**：`FeishuSender` 封装 `lark.Client`（HTTP API）发/patch 互动卡片、发文本、发图片、下载消息图片。
- **复用 runtime**：直接调 `getRuntime().runChatStream(...)`，不绕过共享 agent loop。
- **能力边界**：无 workspace，不暴露文件 read/write/update、shell、skill 或 scheduler；只允许附件与水源工具。
- **审批**：入口默认 `full`。Chat 白名单之外的工具仍会在执行期拒绝；允许的水源写操作自动批准。

## 模块（`app/feishu/`）

| 模块 | 职责 |
|---|---|
| `__main__.py` | 入口 `python -m app.feishu`：`buildRuntime` + `getChatManager` + 审批 full + `FeishuBot.run()` |
| `FeishuConfig.py` | `loadFeishuConfig()` 读 `config/feishu.json`，缺失/空抛 `FeishuConfigError` |
| `FeishuChatStore.py` | 飞书 conversation ID -> Chat ID 持久化（`data/feishu_chats.json`） |
| `FeishuSender.py` | `sendCard`/`patchCard`/`sendText`/`sendImage`/`downloadMessageImage`（lark-oapi） |
| `FeishuBot.py` | `lark.ws.Client` 事件分发 + `onMessage` -> 图片下载+附件+runChatStream + on_event 卡片流式 |

## 配置 `config/feishu.json`（gitignore，模板 `feishu.example.json`）
```json
{
  "app_id": "cli_xxx",
  "app_secret": "xxx"
}
```
`app_id`/`app_secret` 为空则 `loadFeishuConfig` 抛错（守 CLAUDE.md，不硬编码密钥）。

## 在线验收步骤
1. [open.feishu.cn](https://open.feishu.cn) 创建**企业自建应用**，「应用功能 -> 机器人」启用机器人。
2. 「事件与回调 -> 事件配置」选**长连接模式**，订阅 `im.message.receive_v1`。
3. 「凭证与基础信息」拿 `App ID` / `App Secret`。
4. 填 `config/feishu.json`。
5. `python -m app.feishu`（独立进程）。
6. 飞书群/单聊 **@机器人** 发文本或图片。

## 范围与限制（v1）
- ✅ 文本+图片输入、卡片 patch 流式、Chat 映射持久化、生成图回发、auto 审批。
- ⏸ v2：卡片按钮审批、富文本/表格卡片、多群并发限流、@ 解析剥离、私聊。
- **独立进程**：`app.feishu` 与 `app.webserver` 各自 `buildRuntime()`；Chat 历史经 `data/chats/` 共享，内存审批状态不跨进程同步。
- 旧的 `data/feishu_sessions.json` 与对应 Session 不会删除；迁移后飞书使用新的 `data/feishu_chats.json` 映射。
- 依赖 `lark-oapi`（已在 `requirements.txt`）。
