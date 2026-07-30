# Architecture: Canvas LMS Integration

## Overview

sjtuclaw can now read SJTU Canvas (`oc.sjtu.edu.cn`) academic data and download
files into the session workspace, mirroring the `agent/integrations/shuiyuan/` structure.
The agent can list courses / assignments / announcements / quizzes / todo /
files and download a file - all through the standard `Tool` / `ToolExecutor`
path, scoped to a Session (workspace-bound).

Ported from sjtu-agent's `canvas_client.py`, with two deliberate differences:
- **httpx** instead of `requests` (sjtuclaw convention; `ShuiyuanClient` uses httpx).
- **Lean field-picked results** instead of sjtu-agent's heavy `normalize_*`
  machinery - sjtuclaw's agent consumes the data directly, so compact JSON is
  enough and ~800 lines of normalization are unnecessary.

## Module layout

```
agent/integrations/canvas/CanvasConfig.py   # CanvasConfig + loadCanvasConfig (config/canvas.json)
agent/integrations/canvas/CanvasClient.py   # httpx REST client (Bearer, Link pagination, errors)
agent/integrations/canvas/CanvasTools.py    # 8 Tool subclasses
config/canvas.example.json     # example config
app/runtime/__init__.py        # buildRuntime: conditional registration
```

## Config

`config/canvas.json` (optional; missing = no Canvas tools, runtime starts normally):

```json
{ "base_url": "https://oc.sjtu.edu.cn", "token": "<user-generated access token>" }
```

The token is a user-generated Canvas access token (profile > Settings >
Approved Integrations), scoped to the user. **No jAccount SSO automation** -
that is explicitly out of scope (fragile, gray-area). `hasToken` is false for
empty or `YOUR_`-prefixed tokens.

## CanvasClient

`CanvasClient(base_url, token, timeout=15, transport=None)`:

- `httpx.Client` with `Authorization: Bearer <token>` + `Accept: application/json`.
- Token missing -> `CanvasError("missing_token")`.
- `_getJson(path, params)` / `_getAllPages(path, params, max_pages=20)`:
  - httpx has no `response.links` (unlike requests), so `_nextLink` parses the
    `Link` header for `rel="next"`.
  - When following the next link, `params=None` (not `{}`) so the URL's own
    query string is preserved.
  - 401/403 -> `CanvasError("invalid_token")`; >=400 -> `CanvasError("http_error")`.
- Methods return compact field-picked dicts: `listCourses`, `listAssignments`,
  `listAnnouncements`, `listQuizzes`, `getTodo`, `listFolders`, `listFiles`,
  `getFile`, `downloadFile`, `getCourseUpdates` (aggregate).
- `downloadFile(file_id, dest_path)`: get file metadata (`url` field), then
  stream-download (8192-byte chunks) with the authenticated client. `dest_path`
  is absolute (the tool resolves it into the workspace).
- `transport` param injects an `httpx.MockTransport` for tests.

## CanvasTools

Eight `Tool` subclasses (mirror `ShuiyuanTools`):

| Tool | safety | params | action |
|---|---|---|---|
| `canvas_list_courses` | read_only | - | active courses |
| `canvas_list_assignments` | read_only | course_id | assignments |
| `canvas_list_announcements` | read_only | course_id, limit? | announcements |
| `canvas_list_quizzes` | read_only | course_id | quizzes |
| `canvas_get_todo` | read_only | - | cross-course to-do |
| `canvas_list_files` | read_only | course_id, folder_id? | files |
| `canvas_get_course_updates` | read_only | course_id | announcements+assignments+quizzes |
| `canvas_download_file` | write | file_id, target_path | download into workspace |

`DownloadFileTool` resolves `target_path` (relative) through the session's
`PathResolver` so the file lands inside the workspace sandbox - absolute paths,
`..` traversal, and symlink escape are rejected. Errors (`CanvasError`,
`PathResolverError`, bad args) become `ToolResult(is_error=True)` rather than
raising into the agent loop.

## Wiring

`buildRuntime()` (after the MCP block):

```python
_canvas_config = loadCanvasConfig()
if _canvas_config.hasToken:
    _canvas_client = CanvasClient(_canvas_config.base_url, _canvas_config.token)
    for _CT in (ListCoursesTool, ...):
        _tool_registry.register(_CT(_canvas_client))
    _tool_registry.register(DownloadFileTool(_canvas_client, _workspace_manager))
```

Canvas tools are **Session-only** (not in `CHAT_ALLOWED_TOOL_NAMES`), so the
Chat domain (pet / Feishu) cannot call them. Safe default.

## Not included

- **No jAccount SSO / scraper platforms** (phycai/aihaoke/icourse) - out of scope
  (fragile, gray-area). Canvas has a clean Bearer-token API; that is sufficient.
- **No submission bug workaround** - sjtu-agent's `include[]=submission` workaround
  lives in `ddl_checker.py` (not `canvas_client.py`); `list_assignments` uses the
  plain `/assignments` endpoint with `include[]=submission`, which works.
- **No live config reload** - a token change needs a restart (or a future
  `reloadCanvas()` analogous to `reloadModels`).
