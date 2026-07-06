# SJTUClaw Architecture —— Step 6

## 概述

Step 6 实现了 Gateway（FastAPI）、Attachment 管理和 GUI（PyQt6 + React）。所有外部入口统一通过 Gateway 调用 AgentRuntime。

## 整体架构

```
┌──────────┐  ┌─────────────┐  ┌──────────────────┐
│  CLI     │  │  Desktop     │  │  Browser/Web     │
│ (main.py)│  │ (PyQt6+Web) │  │                  │
└────┬─────┘  └──────┬──────┘  └────────┬─────────┘
     │               │                  │
     │    AgentRuntime (direct)         │
     │               │                  │
     │               ▼                  │
     │         ┌──────────┐             │
     └────────►│ Gateway  │◄────────────┘
               │ (FastAPI)│
               └────┬─────┘
                    │
                    ▼
            ┌──────────────┐
            │ AgentRuntime │
            │ (shared)     │
            └──────────────┘
```

## 新增模块

```
gateway/
├── schemas.py              # Pydantic 请求/响应模型
├── gateway_server.py       # FastAPI 主应用
├── session_api.py          # Session REST API
├── attachment_api.py       # Attachment REST API
└── attachment_store.py     # 文件存储 + 元数据索引

frontend/
└── index.html              # React SPA（Session 管理 + Chat + 附件上传）

desktop/
└── app.py                  # PyQt6 + QWebEngineView 桌面应用
```

## API 端点

| Method | Path | 说明 |
|--------|------|------|
| GET | /health | 健康检查 |
| POST | /chat | 聊天（调用 AgentRuntime.run） |
| GET | /sessions | 列出所有 session |
| POST | /sessions | 创建新 session |
| GET | /sessions/{id} | 获取 session 详情 |
| PATCH | /sessions/{id} | 更新 session（重命名） |
| DELETE | /sessions/{id} | 删除 session |
| GET | /ui | 前端静态页面 |
| POST | /attachments?session_id= | 上传附件 |
| GET | /attachments?session_id= | 列出附件 |
| GET | /attachments/{id}?session_id= | 下载附件 |
| DELETE | /attachments/{id}?session_id= | 删除附件 |

## 依赖关系

```
GUI (QtWebEngine) → React (fetch API) → Gateway (FastAPI) → AgentRuntime
CLI (main.py) → AgentRuntime (direct)
```

- Gateway 不知道 LLM
- GUI 不知道 Runtime
- React 前端不知道 Python 后端细节
