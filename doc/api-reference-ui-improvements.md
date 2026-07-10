# API Reference — 前端 UI 改进

本文档记录后续前端 UI 改进中新增/修改的公开接口。

---

## `GET /workspace/list`

**新增于**: `gateway/WorkspaceRouter.py`

列出与键入前缀匹配的子目录名（仅目录），供 WorkspaceDialog 的路径自动补全使用。

### 请求

```
GET /workspace/list?prefix=<partial_path>
```

| 参数 | 类型 | 必需 | 描述 |
|------|------|------|------|
| `prefix` | `str` | 否 | 用户已键入的路径前缀（绝对路径或 `~` 开头）。空值返回空列表。 |

### 响应

```json
[
  {"name": "Projects/", "path": "/home/zhj/Projects"},
  {"name": "Proposal/",  "path": "/home/zhj/Proposal"}
]
```

| 字段 | 类型 | 描述 |
|------|------|------|
| `name` | `str` | 目录名 + 尾分隔符 `/`（供显示用） |
| `path` | `str` | 完整展开后的绝对路径（供填入输入框用） |

### 解析逻辑

1. `~` / `~/` → 展开为 home 目录，列出其所有子目录
2. `~/<subpath>` / `/absolute/path` → 取父目录、取最后路径分量作为过滤前缀
3. 末尾有 `/` 或 `\\` → 列出该目录本身（全子目录），无过滤
4. 父目录不存在或不可访问 → 返回空列表
5. 仅返回目录（`is_dir=True`），文件被过滤

### 错误处理

- 父目录不存在 / 无权限 → 空列表 `[]`（HTTP 200）
- 非法路径 → 空列表（HTTP 200）

### 实现类

- `WorkspaceRouter.createWorkspaceRouter()` 返回的 `APIRouter` 包含此路由
- 实际目录列表委托给 `LocalDirectoryLister.listEntries()`（`gateway/LocalFilesystemAccessor.py`）

---

## 前端接口（`app/webgui/index.html`）

### `WorkspaceDialog`

React 组件，新建 Session 的模态对话框。

#### Props

| 属性 | 类型 | 必需 | 描述 |
|------|------|------|------|
| `onClose` | `() => void` | 是 | 关闭对话框回调 |
| `createSession` | `(workspace: str, title: str) => Promise` | 是 | 创建 Session 异步函数 |
| `initialPath` | `str` | 否 | 预填的 workspace 路径（如 `/session new` 传入 `--workspace`） |
| `initialTitle` | `str` | 否 | 预填的 session 标题 |

#### 内部状态

| 状态 | 描述 |
|------|------|
| `path` | 当前输入的路径 |
| `title` | Session 标题 |
| `val` | 校验结果 `{valid, exists, is_dir, resolved}` 或 `null` |
| `checking` | 校验进行中 |
| `creating` | 创建进行中 |
| `err` | 错误信息 |
| `completions` | 路径补全候选列表 `[{name, path}]` |
| `compIdx` | 当前高亮补全项的索引（-1 表示无选中） |

#### 键盘支持

| 键 | 行为 |
|----|------|
| `↓` | 补全列表高亮下移 |
| `↑` | 补全列表高亮上移 |
| `Tab` | 选中当前高亮项（或第一项），填入路径，触发校验 |
| `Escape` | 关闭补全弹出框 |
| `Enter` | 路径已校验通过则创建 Session，否则触发校验 |

### `CommandPopup`

React 组件，斜杠命令补全弹出框。

#### Props

| 属性 | 类型 | 必需 | 描述 |
|------|------|------|------|
| `items` | `{label, detail?}[]` | 是 | 补全项列表 |
| `selected` | `number` | 是 | 当前选中索引 |
| `onSelect` | `(index) => void` | 是 | 选中回调 |
| `popupRef` | `React.RefObject<HTMLDivElement>` | 是 | 滚动容器 ref（供父组件控制 PgDn/PgUp 滚动） |

#### 键盘支持

| 键 | 行为 |
|----|------|
| `↓` | 高亮下移 |
| `↑` | 高亮上移 |
| `PgDn` | 滚动列表内容向下翻一屏；已在底部时高亮移至末项 |
| `PgUp` | 滚动列表内容向上翻一屏；已在顶部时高亮移至首项 |
| `Tab` | 选中当前高亮项，填入输入框 |
| `Escape` | 关闭弹出框 |
| `Enter` | 提交当前输入 |

### `Favicon`

**新增于** `<head>` 中，类型为 `image/svg+xml` 的 base64 内联 data URI，内容为 `app/webserver/openclaw.svg`（龙虾 logo）。

### 品牌标识（Sidebar）

侧边栏左上角 `.brand-mark` 组件现在包含：
- 18×18px inline SVG（openclaw 龙虾图标）
- 文字 `SJTUClaw`（IBM Plex Sans 17px，`var(--petrol)` 配色）

---

## 修改的 CSS 类

### Workspace 路径补全

| 类名 | 用途 |
|------|------|
| `.ws-complete` | 路径补全弹出容器（absolute 定位、max-height 200px、滚动、阴影） |
| `.ws-comp-item` | 补全项行（flex 布局、hover/active 状态） |
| `.ws-comp-item.active` | 当前高亮项 |
| `.ws-comp-icon` | 📁 图标 |
| `.ws-comp-name` | 目录名 |
| `.ws-comp-path` | 右侧完整路径摘要 |

### 品牌

| 类名 | 用途 |
|------|------|
| `.brand-mark` | 品牌容器（flex 布局，logo + 文字） |
| `.brand-mark svg` | 品牌图标（18×18px） |
