# SJTUClaw Step 6 —— Gateway & External Entry

> README.md 是唯一需求来源。Step0~Step5 已全部完成并通过验收。本任务仅完成 Gateway、图形化入口和附件上传。**不要实现 Scheduler、Workspace、Approval、Skill 等 Step7+ 内容。**

---

# Goal

Step 5 中 AgentRuntime 已预留 session_id 参数，Gateway 直接使用该接口，无需修改 AgentRuntime。
实现 Gateway。Gateway 是所有外部入口访问 Agent Runtime 的统一入口。支持：HTTP API、Session 管理、图形化入口、Session 附件上传。Gateway 不负责 LLM、Tool、Memory、Context、Agent Loop，仅调用 `AgentRuntime.run(...)`。

---

# 全局约束

禁止实现：Scheduler、Workspace、Approval、Download、Skill。不要提前实现。

---

# 架构原则

所有入口 CLI、GUI、Web、Webhook → Gateway → AgentRuntime → Agent Response → Gateway → 客户端。Gateway 不允许 Gateway → LLMClient，必须 Gateway → AgentRuntime。

---

# Gateway

新增：`gateway/gateway_server.py`、`session_api.py`、`attachment_api.py`、`schemas.py`
Gateway 必须长期运行。推荐 FastAPI。

---

# API Protocol

所有请求统一 JSON。不要暴露 Provider，不要暴露 OpenAI，不要暴露 Anthropic。

---

Request 至少：`session_id`、`message`。Response 至少：`assistant_message`、`session_id`、`error`。以后可以扩展 stream。

---

# Session API

Gateway 提供：`POST /chat`、`GET /sessions`、`POST /sessions`、`DELETE /sessions/{id}`、`PATCH /sessions/{id}`。Gateway 全部调用 SessionManager，不要直接修改 Session JSON。

---

# Chat API

`POST /chat` 流程：Receive Request → SessionManager → AgentRuntime.run() → Response。不要 Gateway 拼 Context，不要 Gateway 调 Tool。

---

# Agent Runtime

Gateway 唯一允许调用 `AgentRuntime.run(session_id, user_message)`。Gateway 不知道 Compaction、Memory、Tool、Summary。

---

# Streaming

Gateway 设计必须支持未来扩展 Streaming。即使本 Step 暂不实现，接口不要写死一次 Response。建议预留 `stream=False` 参数。

---

# Attachment

新增：`attachment_store.py`
附件目录：`data/sessions/<session_id>/attachments/`，不要 `data/attachments/` 统一目录。附件必须绑定 Session。

---

# Attachment Metadata

新增：`attachment_index.py`
记录：`attachment_id`、`filename`、`mime_type`、`size`、`created_at`。不要保存文件内容。Metadata 属于 Session。

---

# Upload API

新增：`POST /attachments`
流程：Receive File → AttachmentStore → AttachmentIndex → Session → Return Metadata。不要进入 Agent Runtime。

---

# List Attachment

新增：`GET /attachments`，只能返回当前 Session，不能访问其它 Session。

---

# GUI

新增：`frontend/`，至少实现一个图形化入口。推荐 Textual 或 PyQt 或 Web。必须全部通过 Gateway，不要直接调用 AgentRuntime。

---

GUI 至少支持：输入消息、展示回复、Session 列表、新建 Session、切换 Session、上传附件、展示附件列表、错误提示。

---

# Runtime Reuse

CLI → AgentRuntime。Gateway → AgentRuntime。GUI → Gateway → AgentRuntime。三者必须复用同一套 Runtime，不得复制聊天逻辑。

---

# Atomic Task 1

实现 Gateway Server。Test：启动，访问 `GET /health` 成功。

---

# Atomic Task 2

实现 Session API。Test：创建、删除、切换 Session，正常。

---

# Atomic Task 3

实现 Chat API。Test：POST `/chat` 能够调用 AgentRuntime。

---

# Atomic Task 4

实现 Gateway Schema。Request、Response 统一。Test：非法请求返回 400。

---

# Atomic Task 5

实现 AttachmentStore。Test：上传文件，保存 Session 目录。

---

# Atomic Task 6

实现 Attachment Metadata。Test：列出附件，只能当前 Session。

---

# Atomic Task 7

实现 GUI。Test：发送消息、创建 Session、切换 Session、上传附件，全部成功。

---

# Atomic Task 8

异常处理。Gateway 不能因为一次请求失败退出。附件不存在返回 404。Session 不存在返回 404。Runtime 异常返回 500。

---

# Atomic Task 9

代码整理。
依赖：GUI → Gateway → AgentRuntime → SessionManager → ContextBuilder → LLMClient
Gateway 不知道 LLM。GUI 不知道 Runtime。

---

# 最终验收

## Gateway
✔ 长期运行
✔ HTTP API
✔ Session API
✔ Chat API

---

## Runtime
✔ Gateway 不调用 LLM
✔ Gateway 仅调用 AgentRuntime
✔ Runtime 完整复用

---

## Session
✔ 创建
✔ 删除
✔ 切换
✔ 查询

---

## Attachment
✔ Session 绑定
✔ Metadata
✔ 上传
✔ 查询
✔ Session 隔离

---

## GUI
✔ 图形化入口
✔ Session 管理
✔ 上传附件
✔ 消息展示

---

## Error
✔ Runtime 崩溃不退出 Gateway
✔ 非法 Session
✔ 非法附件
全部正确处理。

---

## README
确认 Step6 全部完成。不要实现 Scheduler、Workspace、Approval、Skill。

---

# Forbidden

禁止新增：Scheduler、Workspace、Approval、Download Tool、Skill。全部禁止。

---

完成全部验收后，仅输出：
```
Step6 completed successfully.
```