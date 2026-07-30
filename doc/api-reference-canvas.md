# API Reference: Canvas LMS Integration

Public surface for the Canvas integration (`agent/integrations/canvas/`).

## `agent.integrations.canvas.CanvasConfig`

### `CanvasConfig` (dataclass)
```python
@dataclass
class CanvasConfig:
    base_url: str = "https://oc.sjtu.edu.cn"
    token: str = ""

    @property
    def hasToken(self) -> bool   # False for empty / YOUR_-prefixed tokens
```

### `loadCanvasConfig() -> CanvasConfig`
Read `config/canvas.json`. Returns defaults (empty token) if missing. Raises
`CanvasConfigError` if present but malformed.

### `saveCanvasConfig(config: CanvasConfig) -> None`

### `CanvasConfigError(Exception)`

## `agent.integrations.canvas.CanvasClient`

### `CanvasError(Exception)`
```python
class CanvasError(Exception):
    code: str            # missing_token | invalid_token | http_error | timeout | ...
    message: str
    status_code: int | None
```

### `CanvasClient(base_url, token, timeout=15.0, transport=None)`
```python
def listCourses(self) -> list[dict]
def listAssignments(self, course_id: int) -> list[dict]
def listAnnouncements(self, course_id: int, limit: int = 20) -> list[dict]
def listQuizzes(self, course_id: int) -> list[dict]
def getTodo(self) -> list[dict]
def listFolders(self, course_id: int) -> list[dict]
def listFiles(self, course_id: int, folder_id: int | None = None) -> list[dict]
def getFile(self, file_id: int) -> dict
def downloadFile(self, file_id: int, dest_path: str) -> str   # returns saved path
def getCourseUpdates(self, course_id: int) -> dict
def close(self) -> None
```
All raise `CanvasError` on failure. `transport` accepts an `httpx.BaseTransport`
(e.g. `httpx.MockTransport`) for tests.

Returned dicts are compact field-picked (id, name, due_at, html_url, ...);
`downloadFile` streams to `dest_path` (absolute).

## `agent.integrations.canvas.CanvasTools`

Eight `Tool` subclasses. Constructors: read-only tools take `CanvasClient`;
`DownloadFileTool` takes `(CanvasClient, WorkspaceManager)`.

| Tool name | safety | required params | optional params |
|---|---|---|---|
| `canvas_list_courses` | read_only | - | - |
| `canvas_list_assignments` | read_only | `course_id:int` | - |
| `canvas_list_announcements` | read_only | `course_id:int` | `limit:int` |
| `canvas_list_quizzes` | read_only | `course_id:int` | - |
| `canvas_get_todo` | read_only | - | - |
| `canvas_list_files` | read_only | `course_id:int` | `folder_id:int` |
| `canvas_get_course_updates` | read_only | `course_id:int` | - |
| `canvas_download_file` | write | `file_id:int`, `target_path:str` | - |

`execute` returns `ToolResult(result=json(compact data), is_error=False)` on
success; `ToolResult(result=message, is_error=True)` on `CanvasError` /
`PathResolverError` / bad args. `canvas_download_file` resolves `target_path`
(relative) into the session workspace via `PathResolver` (rejects absolute /
traversal / symlink escape).

## `app.runtime` (runtime bridge)

`buildRuntime()` registers Canvas tools if `config/canvas.json` has a token:
```python
_canvas_config = loadCanvasConfig()
if _canvas_config.hasToken:
    _canvas_client = CanvasClient(_canvas_config.base_url, _canvas_config.token)
    # 7 read-only tools + DownloadFileTool
```
Canvas tools are Session-only (not in `CHAT_ALLOWED_TOOL_NAMES`).

## Config file

`config/canvas.json` (optional):
```json
{ "base_url": "https://oc.sjtu.edu.cn", "token": "<access token>" }
```
