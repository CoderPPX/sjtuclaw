# Web UI 重设计与性能优化方案

## 1. 目标与边界

本方案以用户提供的 Gemini 界面截图为参考，提炼其“窄侧栏、安静深色背景、单一主任务、底部浮动输入框”的交互结构，重做 SJTUClaw Web UI 的信息层级和视觉语言。

本次目标：

- 让用户打开页面后立即知道“当前上下文是什么、下一步在哪里输入”。
- 保留 Session、Chat、附件、流式输出、工具调用、审批、任务、设置、重命名、删除和附件预览等已有功能。
- 让首屏更轻、更快，减少首次渲染和流式回复期间的无效工作。
- 在桌面端接近 Gemini 的空间组织方式，在窄屏端保持可用，而不是简单压缩桌面布局。
- 不改变 Agent、Gateway、Session/Chat 持久化和 API 合同；所有改动限定在 Web UI、静态资源构建和必要的静态缓存策略。

本次不做：

- 不复制 Gemini 的品牌、图标、文案或专有交互。
- 不引入新的前端框架、状态管理库或 CSS 框架。
- 不增加后端功能来“伪造” Search、Images、Library 等 Gemini 专属入口；没有后端能力的入口不显示。
- 不把权限、审批和工具结果隐藏到用户无法发现的地方。

## 2. 当前实现审计

### 技术结构

- `app/webgui/app.jsx`：React 18 单文件 SPA，包含 Shell、消息、工具调用、设置、任务、审批、附件预览等组件。
- `app/webgui/app.css`：主要视觉样式和多主题 token。
- `app/webgui/index.html`：入口 HTML，仍包含一套较大的内联基础样式，并加载 `fonts.css`、`app.css`、本地 bundle。
- `scripts/build-webgui.sh`：esbuild JSX 构建脚本。
- `app/webserver/server.py`：FastAPI 静态资源和入口页面服务；API 继续复用 Gateway。
- 当前 React、ReactDOM、marked 和 highlight.js 已由 `app.js` 本地 bundle 提供，运行时不依赖第三方 CDN。

### 现有问题

1. 视觉层级冲突

   `index.html` 和 `app.css` 各自定义颜色、表面、间距和主题 token，形成“Workbench 内联样式 + Studio 外部样式”的叠加关系。修改一个控件经常需要同时检查两处 CSS，且不同主题下的对比度和阴影不一致。

2. 首屏过度解释

   Empty state 同时展示长段说明、状态徽章、边界说明和装饰图形。它传达了很多内部概念，却没有 Gemini 参考图那种明确的单一焦点：欢迎语和输入框。

3. Sidebar 信息密度偏高

   品牌、Chat/Session 切换、Settings、创建按钮、计数、Session ID、workspace、运行状态和更多菜单同时常驻。Session ID 对普通用户价值低，却占用视觉空间。

4. 顶栏操作过多

   当前上下文、workspace、文件、主题、状态、权限模式、审批、任务都挤在同一行。窗口变窄时容易发生拥挤，用户也难以区分“当前状态”和“可执行操作”。

5. 消息渲染存在重复工作

   `App` 状态变化会触发整个组件树更新；消息区在 render 中重复执行 `messages.filter(...)`、`groupToolRuns(...)`，每个 Markdown 消息也可能重复调用 `marked.parse(...)`。长会话和逐 token 流式输出时，这些工作会放大。

6. 网络与轮询可以收敛

   首次加载由多个 effect 分别请求 Session、Chat、权限和任务数据；任务与审批状态使用定时轮询，未充分利用页面可见性和请求取消。切换上下文时，旧请求返回仍可能触发无效更新。

7. 静态资源仍可进一步整理

   依赖已本地化，但入口 CSS 和 `app.css` 有重复基础规则；静态资源缓存只有 300 秒，字体、CSS 和 JS 没有长期 immutable 缓存策略。

## 3. 视觉方向：SJTUClaw Quiet Workspace

### 3.1 参考 Gemini 的结构，不复制品牌

参考图中值得保留的结构：

- 固定窄侧栏承载品牌、创建入口和 Recents。
- 主区域使用大面积留白，欢迎语与输入框成为唯一视觉焦点。
- 输入框是圆角浮层，附件/扩展入口在左侧，模型或运行模式在右侧。
- 深色背景使用非常克制的中心环境光，不使用大面积彩虹渐变。

SJTUClaw 的差异化表达：

- 只保留 Light / Dark 两档：Light 使用 ChatGPT 风格的中性白与绿色操作色，Dark 使用 Gemini 风格的石墨灰与柔和蓝信号色；避免通用蓝紫 AI 渐变。
- Session 和 Chat 以“上下文胶囊”表达能力边界：Chat 是对话与附件，Session 是工作区与工具。
- 工具调用、审批和任务状态使用清晰的状态线和文字，不用装饰性仪表盘取代信息。

### 3.2 统一 token

只保留 Light / Dark 两套 token，放入 `app.css`，`index.html` 的内联样式只保留必要的首屏防闪烁规则，最终逐步移除重复规则。

| token | 深色默认值 | 用途 |
| --- | --- | --- |
| `--canvas` | Dark `#131314` / Light `#f7f7f8` | 页面背景 |
| `--sidebar` | Dark `#1e1f20` / Light `#f0f0f0` | 侧栏背景 |
| `--surface` | Dark `#252627` / Light `#ffffff` | 输入框、菜单、浮层 |
| `--surface-hover` | `#2c2c2c` | hover/pressed |
| `--text` | `#f1f1f1` | 主文字 |
| `--text-muted` | `#a7a7a7` | 辅助文字 |
| `--text-faint` | `#737373` | 次要元信息 |
| `--line` | `rgba(255,255,255,.10)` | 分隔线 |
| `--accent` | Green / Blue / Purple / Orange / Yellow / Rose | 主操作、焦点、运行状态，独立于 Light / Dark |
| `--danger` | Dark `#f28b82` / Light `#c94a40` | 错误、拒绝、危险操作 |
| `--shadow` | `0 16px 40px rgba(0,0,0,.28)` | 浮层阴影 |

颜色数量控制在中性灰 + 一个主色 + 一个错误色。浅色主题沿用同一命名和层级，仅替换 token，不再复制整套组件规则。

### 3.3 字体与形态

- 继续使用已随仓库提供的 IBM Plex Sans；正文、按钮和导航使用 Sans，代码和 Session 短 ID 使用 IBM Plex Mono。
- 欢迎语使用 40–56px、`text-wrap: balance`，正文限制在约 60–65 个字符宽度。
- 侧栏宽度桌面端固定为 264px；主内容采用 `minmax(0, 1fr)` 和 `max-width: 920px`，避免超宽屏拉伸。
- 只使用两类圆角：容器 18px，控件 10–12px；不让每个标签都变成胶囊。
- 去掉大面积噪声滤镜和多层阴影；环境光使用一个低透明度径向背景，避免持续触发昂贵的视觉效果。

## 4. 信息架构与交互方案

### 4.1 新 Shell

将当前根布局整理为语义化结构：

```text
AppShell
├── Sidebar
│   ├── Brand
│   ├── New chat / New session
│   ├── Context switcher (Chat / Session)
│   └── Recents
├── Main
│   ├── CompactHeader
│   ├── ConversationViewport
│   └── ComposerDock
└── OverlayLayer
    ├── ApprovalBanner
    ├── AttachmentPreview
    ├── ContextMenu
    ├── SettingsDialog
    └── Task/History panels
```

### 4.2 Sidebar

- 顶部只保留 SJTUClaw 标识和收起按钮。
- “New chat”作为最高优先级操作；Session 创建仍保留，但以次级文字按钮或 Context switcher 的动作呈现。
- Chat/Session 切换改为一行 segmented control，明确显示能力边界，不再使用两行说明堆叠。
- Recents 列表默认显示标题和最近状态；隐藏短 ID，workspace 只在 Session 且有值时显示为一行截断文本。
- 当前项使用低对比度背景和左侧 accent 标记；运行、等待审批、错误只显示一个小状态点和可访问文本。
- Rename/Delete 继续使用自定义 context menu，菜单定位限制在视口内，Escape 和点击外部关闭。
- 桌面端可收起侧栏为 72px；移动端变为从左侧滑出的 drawer，并保留明显的关闭按钮。

### 4.3 主区域

- 顶栏只保留居中的 Chat / Session 切换；没有上下文时不显示占位标题、idle 或 context badge。
- Tasks 作为侧栏入口打开；Approval History 不提供常驻入口，待审批仍在消息区以 banner 显示。
- 主题模式和 accent color 在 UI 设置中分开选择，并分别写入当前入口的 `config/webgui.json` 或 `config/webserver.json`；不使用 `localStorage`。approval mode 固定在 Composer 的发送按钮左侧。
- Empty state 只保留欢迎语和 Composer；首次打开默认进入 Chat，不自动选择最近的 Session/Chat。
- 有消息时，消息列左对齐并限制最大宽度；用户消息与 assistant 消息采用不同的轻量表面，不做每条消息的厚重卡片。
- 连续工具调用保持一个可折叠 `ToolGroup`，默认只显示 `Called N tools`、运行状态和耗时；展开后查看每一步输入输出。
- 审批在消息流顶部显示为固定但不遮挡输入的 inline banner；移动端使用底部 sheet，确保 Approve/Reject 可触达。

### 4.4 Composer

- Composer 固定在主内容底部并使用单一浮层表面：左侧附件按钮，中间 textarea，右侧发送/停止按钮。
- Chat 和 Session 的 placeholder 清晰描述边界，不在输入框下方重复大段说明。
- 继续支持 Enter 发送、Shift+Enter 换行；IME composition 期间禁止发送，保留现有 `compositionstart/compositionend` 处理。
- 拖拽文件时只在 Composer 附近显示轻量 Drop overlay；上传进度显示在 Composer 顶部，不推动消息布局。
- 输入框获得焦点时只使用 accent 外描边，不增加明显发光动画。

## 5. React 组件与状态重构

保持单一构建入口，但将 `app.jsx` 按职责拆成可维护模块，避免一次性重写和行为漂移：

1. `ui/Shell.jsx`：侧栏、顶栏、布局和 drawer。
2. `ui/Conversation.jsx`：消息列表、Empty state、工具组和消息动作。
3. `ui/Composer.jsx`：输入法、命令补全、上传、发送和 abort。
4. `ui/overlays.jsx`：审批、设置、任务、重命名、附件预览。
5. `state/useContextStore.js`：Session/Chat 列表、当前上下文和切换请求。
6. `state/useRunStore.js`：streaming、审批、任务运行状态。
7. `lib/api.js`：统一 fetch、AbortController、错误转换和 JSON 响应检查。

拆分只改变前端组织，不改变后端 API。每次拆分后先构建和运行测试，再进行视觉改动。

派生数据使用 `useMemo`：

- `activeItems`、当前上下文、可预览附件。
- 已过滤的消息数组和 `groupToolRuns` 结果。
- Composer placeholder、任务预览和权限摘要。

高频组件使用 `React.memo`：

- 单条 `MessageRow`、`ToolGroup`、附件缩略图和 Recents 项。
- 只有当前 streaming 消息允许高频更新，其余消息保持引用稳定。

## 6. 性能优化方案

### 6.1 首屏与静态资源

- 保持 React/ReactDOM/marked/highlight.js 本地 bundle，不恢复 CDN；Markdown 代码块通过 highlight.js 做本地语法高亮。
- 把重复的入口内联 CSS 合并到 `app.css`，保留最小的首屏主题注入脚本。
- 对 `app.js`、`app.css`、字体和 favicon 使用文件指纹或构建版本查询参数，服务端设置 `Cache-Control: public, max-age=31536000, immutable`。
- `index.html` 保持短缓存或 `no-store`，因为它包含运行时 UI 配置；静态资源不随 UI 配置变化而失效。
- 为字体设置 `font-display: swap`，只预加载默认主题实际使用的 Sans 常规字重，不预加载全部字体。
- 生产构建关闭 source map 或通过配置按需生成，开发模式保留 source map。

### 6.2 消息流渲染

- 对 streaming token 使用 `requestAnimationFrame` 批量提交，目标为每帧最多一次状态更新，而不是每个 token 触发一次 React render。
- 用 `streamingContentRef` 保存未提交片段，结束或 abort 时一次性合并到消息 reducer，保证持久化内容完整。
- Markdown 解析增加以 `message id + content hash` 为键的缓存；streaming 期间只解析当前消息，结束后缓存最终 HTML。
- 消息列表使用稳定 key 和 `React.memo`，避免历史消息因底部内容变化全部重绘。
- 长会话分阶段渲染：默认保留最近窗口，向上滚动到顶部时再加载或渲染更早的消息；工具输出超过阈值时只显示截断预览并按需展开。
- 自动滚动只在用户接近底部时执行；用户向上阅读历史时不抢夺滚动位置。

### 6.3 网络请求与轮询

- 首次加载的独立只读请求使用 `Promise.all`，并使用统一的 `api()` 检查 HTTP 状态和 JSON 错误。
- Session/Chat 切换、消息刷新和附件预览使用 `AbortController`；新上下文切换时取消旧请求，响应必须校验 owner id。
- 任务和审批轮询在 `document.visibilityState === "hidden"` 时暂停，恢复可见时立即刷新一次。
- 轮询间隔采用退避：空闲时更长，有运行/审批时短；多个状态请求合并，避免重复 timer。
- 命令补全保持 debounce，并在输入为空、composition 中或请求过期时直接取消。

### 6.4 CSS 与浏览器绘制

- 合并重复的基础选择器，建立单一 z-index 表和单一 motion token。
- 只对 `transform`、`opacity`、`background-color` 做过渡；删除频繁变化的 `width/height/top/left` 动画。
- 默认不使用全屏 noise SVG 和多层 backdrop-filter；需要层次时使用不透明/低透明度表面。
- `prefers-reduced-motion` 下禁用入场、状态脉冲和 streaming 光标动画。
- 附件 PDF/图片预览保持按需挂载，不在主消息列表预加载。

## 7. 服务端静态缓存调整

在 `app/webserver/server.py` 中把入口和静态资产缓存分开：

- `/`、`/ui`：继续动态注入 UI 配置，生产环境短缓存或 `no-store`。
- `/static/app.js`、`/static/app.css`、`/static/fonts/*`：生产环境长缓存；开发模式 `no-store`。
- 不缓存会携带用户上下文或审批数据的 API 响应。
- 静态缓存策略通过一个小的 `_staticCacheHeaders(path, dev)` 函数集中管理，并添加测试覆盖，防止 API 被误设为 immutable。

如果暂时不引入文件指纹，则先使用构建版本 query 参数；后续再在 build script 中生成 manifest，避免旧浏览器继续使用旧 bundle。

## 8. 分阶段执行顺序

### Phase 0：基线与回滚点

- 以 `c1d4134` 为基线，记录 bundle 大小、入口响应时间、首次可交互时间和长消息滚动表现。
- 运行现有 Python 测试、前端 build、静态资源 URL 检查。
- 建立 UI 截图基线：空 Chat、空 Session、长消息、工具链、审批、设置和附件预览。

### Phase 1：视觉基础与 Shell

- 把 token 收敛到 `app.css`，清理 `index.html` 重复基础样式。
- 实现新 Shell、窄侧栏、Recents、紧凑顶栏、移动 drawer 和统一按钮/焦点样式。
- 保留原有事件处理和 API 调用，仅调整组件结构与 class。

### Phase 2：Empty state 与 Composer

- 按 Gemini 参考图重做欢迎区和 Composer。
- 保留 Session/Chat placeholder、IME、命令补全、附件拖拽、上传进度和 abort。
- 验证首次打开、无当前上下文、创建上下文和切换上下文的状态。

### Phase 3：消息、工具和 Overlay

- 重做 assistant/user 消息层级和工具链折叠摘要。
- 把审批、任务、设置、附件预览整理为统一 OverlayLayer。
- 检查键盘导航、Escape 关闭、焦点回收和移动端底部 sheet。

### Phase 4：性能改造

- 引入组件拆分、`React.memo`、`useMemo`、Markdown 缓存和 rAF streaming 批处理。
- 增加请求取消、可见性轮询和首次请求合并。
- 合并 CSS、调整静态缓存和字体加载。

### Phase 5：回归与验收

- 桌面宽度：1280、1440、1920；移动宽度：390、768。
- 深色默认主题和浅色主题各验证一遍；至少检查对比度和 focus-visible。
- 运行构建、Python 测试、compileall、diff check，并执行浏览器 smoke test。
- 只有当视觉、功能和性能验收均通过后，再创建一个范围明确的 Git commit。

## 9. 验收标准

### 功能

- Chat/Session 创建、切换、重命名、删除和刷新后状态正确。
- Chat 不能访问 workspace、文件读写和 shell；Session 的 workspace、工具和权限行为不变。
- Enter/Shift+Enter 和中文输入法 composition 行为不回归。
- 附件上传、预览、下载、流式回复、abort、工具调用折叠和审批流程正常。
- 任务面板可从侧栏打开、关闭、刷新；待审批时操作仍清晰可见，Approval History 不占用主界面空间。

### 视觉

- 首屏只有品牌、Recents、欢迎语和 Composer 主焦点；不存在重复的大段说明。
- 侧栏在桌面端稳定为窄栏，移动端可抽屉式打开。
- 组件只使用统一 token；没有未解释的第二套颜色、圆角或阴影。
- hover、pressed、focus、loading、empty、error 和 reduced-motion 状态完整。

### 性能

- 生产页面不请求第三方 CDN。
- 首屏静态资源请求数量不因重设计增加；app.js/app.css 可命中长期缓存。
- 流式回复时历史消息不重复 Markdown 解析，单帧 React 更新不超过一次。
- 长会话滚动和工具链展开无明显卡顿；切换上下文不会显示旧请求结果。
- 生产构建和现有 540 个 Python 单元测试全部通过。

## 10. 风险与回滚

- 所有后端 endpoint、请求体和持久化格式保持不变；出现问题时可只回滚 Web UI commit。
- 先迁移 class 和组件边界，再改视觉 token，避免一次性同时改变行为和样式。
- 每个阶段保留可运行版本；性能优化若造成流式时序或 IME 回归，优先回退 rAF/缓存层，不回退功能修复。
- 不删除现有 Settings、Approval、Task 和附件能力，只改变其默认呈现层级。
