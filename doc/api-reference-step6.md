# SJTUClaw API Reference —— Step 6

## Gateway Server

### 启动

```bash
python app/desktop/DesktopApp.py   # 启动桌面应用（含 Gateway）
```

或通过 Main.py 直接 CLI 模式：
```bash
python Main.py          # 纯 CLI 模式（不启动 Gateway）
```

## Gateway API

### Chat

**POST /chat**
```json
// Request
{
  "session_id": "uuid-string",
  "message": "user message text",
  "stream": false
}
// Response
{
  "assistant_message": "reply text",
  "session_id": "uuid-string",
  "error": null
}
```

### Sessions

**GET /sessions**
```json
// Response
[{
  "session_id": "uuid",
  "title": "Session title",
  "created_at": "iso8601",
  "updated_at": "iso8601",
  "message_count": 10,
  "compacted_up_to": 0
}]
```

**POST /sessions**
```json
// Request
{"title": "My Session"}
// Response: SessionResponse
```

**DELETE /sessions/{id}** → `{"ok": true}`

**PATCH /sessions/{id}**
```json
// Request
{"title": "New Title"}
// Response: SessionResponse
```

### Attachments

**POST /attachments?session_id=<id>**
- Content-Type: multipart/form-data
- Field: `file` (binary)

**GET /attachments?session_id=<id>**
→ `list[AttachmentResponse]`

**GET /attachments/{attachment_id}?session_id=<id>**
→ File download (FileResponse)

**DELETE /attachments/{attachment_id}?session_id=<id>** → `{"ok": true}`

## 前端 (React SPA)

- **框架**：React 18 (CDN) + Babel standalone
- **功能**：Session 列表、新建/切换/删除 Session、消息展示、附件上传/列表、错误提示
- **通信**：fetch API 调用 Gateway REST API

## 桌面应用 (PyQt6)

```python
# app/desktop/DesktopApp.py
class DesktopApp(QMainWindow):
    """PyQt6 窗口，内嵌 QWebEngineView 加载 React 前端"""
```

- 后台线程运行 Gateway (uvicorn)
- QWebEngineView 加载 http://127.0.0.1:8765/ui
- 退出时自动保存所有 session
