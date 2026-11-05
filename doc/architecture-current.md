# 当前核心架构（2026-10-17）

支持 PC 浏览器与 Qt WebGUI。CLI 已移除；pet/feishu 源码保留，不提供新版接口兼容性保证，不检查它们的运行兼容性。移动端不属于验收范围。

## 单一执行与数据链

`PC WebGUI → Gateway → PydanticConversationRunner → PydanticAI native models/toolsets → SQLite repository`。

Scheduler 与手动压缩使用同一 runner/owner/workspace 互斥边界。调度器在 FastAPI lifespan 中绑定事件循环、启动/停止，不保留同步 AgentRuntime 或额外 standalone loop。

`ConversationRecord` 包含 typed owner、固定 workspace、模型/审批选择、完整原生 history、summary、原生消息索引的 compacted_up_to、已展示附件与 Skill usage。`ConversationService` 直接操作 repository，没有 legacy JSON 写入、对象缓存或 global current owner。当前浏览对象由前端明确选择。

`HistoryCodec` 序列化原生 provider messages，单向生成文本/工具/图片/错误 UI 卡片。未显示的能力加载/可见性/provider metadata 仍保留在原生 history。错误用 metadata 标记，不用文本 sentinel。持久化前不会把原生 history 转成旧消息类。

错误展示由 `UserMessages.errorDescriptor` 统一提供 `code/params/message/detail`：已知错误使用简洁翻译（含 HTTP 402 余额不足），未知错误直接显示上游原因或异常文本；`message` 包含可用的 HTTP 状态码，`detail` 保留脱敏后的诊断文本，不包含 traceback。HTTP、SSE 和原生 history 的错误 metadata 使用同一展示协议。通用失败代码不能覆盖具体原因；旧 history 在单向投影时脱敏，数据库中的既有记录保持不变。错误始终按纯文本渲染。

## 上下文、模型和并发

ContextBuilder 生成原生 scaffold。RuntimeCapability 在每次 provider 请求前计算当前模型的输入预算，并只修改 provider 请求视图；图运行状态与 repository 保留原始 native messages。压缩以完整 turn 或已完成的工具组推进游标，保留近期调用/返回配对；已归档的工具加载协议在请求视图中重放。请求副本复用 PydanticAI 的原生历史清理（修复中断调用）与 model.prepare_messages；为该内部 helper 将实际已验证版本固定为 2.32.1，升级需回归协议测试。capture_run_messages 在失败、取消和限额退出时保留进展。自动与手动压缩复用 CompactionManager。

模型配置含 context_size（默认/上限 1,000,000）与 compaction_threshold（默认 900,000，小窗口缺省按 90%）。支持十进制 K/M；max_tokens 是独立输出预留。有效输入预算还预留内部安全余量。辅助摘要按 run 绑定的 catalog snapshot 执行，独立 90 秒请求超时及最多 16 段，usage 在 runs.usage_json 的 auxiliary 中记录，尚不合并进主 RunUsage 的硬 token cap。

ToolResultPolicy 对业务结果统一交付 `{truncated, content}`；文本最多 20,000 Unicode 字符，JSON payload 采用合法结构前缀裁剪，超限截尾。BinaryContent 和工具加载协议保留原生格式；不再按历史工具数量二次截断，不新增通用结果读取工具。SSE/history 卡片使用同一 JSON 结果，旧历史继续可读。

每次运行绑定一次 model catalog context；后续工具、视觉判断和辅助请求使用该请求快照。tools/vision 声明分别控制能力暴露和图片输入。原生 RunUsage 跨 deferred 续跑累积，避免审批后重置预算。

同一 owner 与同一 Session workspace 串行，不同 owner/workspace 可并发。owner 执行权覆盖读取最新记录、运行和提交，DELETE/compact 共用生命周期边界。历史使用独立 history_revision，最终 history 与 run 终态在同一个短事务中提交；标题/权限/模型等元数据写入不会覆盖历史。最终 done 事件在历史成功保存之后发出。

每次提交具有独立运行句柄和 CancellationToken，注册前断线也只取消该提交；停止可携带 run_id，旧请求不会取消下一轮。取消与超时的持久化使用有界 shield。运行策略（含默认 max_retries=3）按运行快照传入原生 API；独立只读工具使用原生并行，变更工具保留 sequential/资源约束。内部输出 RetryPromptPart 不投影为工具错误；诊断仅记录原生响应的结构、计数、结束原因与预算，不把它当作已经观测到的上游原始响应。

客户端按代次与运行引用管理，旧代次释放后在后台关闭。每次工具执行重新读取权限，并绑定到该工具任务的 Context；不把并行调用的权限快照写回共享 owner 对象。工作流继承模型/用量/取消 Context，线程池每个工作项复制 Context。SDK HTTP 客户端归属其原生执行，在所属事件循环内关闭；代理配置显式传递，不临时修改 os.environ。

UI 运行状态和交互按 owner + run generation 隔离。历史请求核对消息 revision，集合请求核对 mutation revision，配置提交完成后才发送对应消息。React 分段身份与逻辑 run_id 分离；每个 owner 有独立消息子树。保存失败保留当前浏览器的未保存结果并显示简短失败状态，不把 UI 历史回写到模型。

## 权限与交互

`PermissionPolicy` 做执行决定，`PermissionRules` 管理模式和 allow/deny 规则（持久化成功后才发布新规则）。外部写、workspace 写与 shell 继续保留既有策略，不借清理改变 rule scope/审批优先级。

`InteractionBroker` 的 pending 项绑定 owner_type、owner_id、run_id、tool_call_id；Gateway 只回答相应类型、仍在 pending 的项目。问题答案校验 options/allow_chat，重复提交不再次执行。repository 记录问题、审批、决议和运行终态；run 结束清理未完成 interaction，不再使用 JSON polling/input() transport。

GUI 的 Always allow 将工具签名逐字符编码为字面值 glob，复用现有规则字段、scope 与审批优先级；手写通配规则仍有效。审批 timeout_seconds<=0 无限等待；GUI 倒计时仅展示，卡片终态来自 Backend 事件或决议，不能由本地计时器伪造拒绝。

SchedulerStore 通过既有 jsonFileLock 在锁内合并任务变更。运行完成保留期间写入的取消、禁用及编辑；任务状态和单次执行结果分别保存，owner 删除后不重建历史。取消只停止未来触发，已开始的运行按原有策略结束。新 GUI 周任务使用星期名称，旧数字 cron 保持 APScheduler 的周一=0 语义，由 next_run_at 展示实际执行日期。

调度遇到 owner、workspace 或运行容量繁忙时保持 queued，在同一 backend loop 内重试唯一 Runner；重试前读取最新任务，取消、禁用、删除或编辑立即影响尚未开始的工作。只有 Runner 发出 start 才标记 running。运行句柄在退出时发布真实终态，调度历史复用原生 run_id，并保留 limited/cancelled/failed，不能根据回复文本推断成功。未获执行权的单次任务不消耗执行机会。

GUI 的校验/补全请求绑定输入快照和序号；创建会话的迟到响应只在导航票据仍有效时激活。输入框继续非受控并保留 IME 处理，异步清空需要核对草稿版本。上传按 owner/upload ID 跟踪，当前 owner 存在待完成上传时，按钮及发送入口共同阻止提交；仍由现有附件登记和 Runner 请求准备链路传递文件。

Providers/Runtime 保存期间锁定相关表单字段，避免响应覆盖等待期间的新编辑；失败后解锁并保留输入。创建定时任务同时使用同步防重入标志和表单进行中状态，失败保留草稿以供重试。

旧 Tool、ToolRegistry、ToolExecutor、同步 provider adapters 与重复 ShellManager 已删除。原子能力由 async native toolsets 提供，集成客户端保留；Skill script 执行独立经过 shell 授权。

## 命令与路径

CommandExecutor 统一 Shell/Skill argv 的异步进程监督，无 ShellManager、new_shell 或 cwd/env 状态文件。run_command(command, workdir=".", timeout=None) 每次独立执行；cd/export/venv 激活只在本次调用有效。相对目录固定基于 Session workspace；绝对路径按模式检查。命令默认 60 秒，严格 1..3600 秒，stdout/stderr 共用有界前缀预算；超时保留部分输出。

普通文件工具与命令 workdir 的真实路径在非 Full 模式内限定 workspace；Full 允许外部路径，仍受 OS 权限约束。Skill 内部资源始终限定 Skill 目录。审批显示实际目录、Shell、超时，执行前刷新 owner 权限模式。未启用 OS sandbox，cwd 参数限制不约束任意命令的文件/网络访问。

POSIX 使用独立进程组 TERM/grace/KILL，Windows 使用 kill-on-close Job Object。Windows/macOS 未在本机实测；Windows 创建进程到加入 Job 之间存在短窗口，主动脱离进程组的 daemon 不在无 sandbox 的清理保证内。不同 Session 访问同一外部目录不增加路径锁。真实 data/shells 保留，运行期不读取或恢复。

## 水源工具

模型使用 topic_id+post_number（URL 尾号，允许编号空洞）；post_id 仅内部使用，visible_floor 删除。精读批量最多 20 个 post_numbers，去重保序并返回 missing_post_numbers；正文名 content，源正文缺失时明确 HTML fallback。username/name 始终存在。回复默认 post_number=1，显式不存在的目标报错；无隐式 read→reply target。骰子、附件追加与签名保留。

点赞/表情确保添加，已存在与新增统一 succeeded；本进程串行，toggle 超时先核实，不盲目重发。不承诺与网页并发操作的分布式原子性。create_shuiyuan_topic/check_shuiyuan_replies 保留实现，Chat/Session/Scheduler 均不加载。

## 保留数据的迁移

`LegacyMigration` 只处理历史文件与 schema v1 数据，不作为执行 fallback。旧 JSON 消息导入原生 history，压缩游标按原生消息映射并向完整 turn 边界取整；原文件不删除。schema v1 SQLite 的旧游标与错误 sentinel 保留原升级逻辑，v1/v2 原子升级到 v3 并加入 history_revision；重复初始化不重复转换，不改写原生历史。tombstone 防止已删除会话被旧文件重新导入。

损坏、缺少 ID 或不可读的旧历史文件单独记录并跳过，不阻止 SQLite 的正常使用和其他文件导入；源文件保持只读。

## 验证与历史测试

删除针对已移除实现的测试/CLI 测试；混合测试保留仍有效的集成客户端、配置、协议和算法断言。新 native suites 覆盖实际 runner、history、压缩、迁移、权限规则、交互、并发、CRUD 与 SSE；完整 bootstrap 也以临时配置和模拟模型验证。retained pet/feishu 测试位于 tests/deprecated。

`scripts/test-backend.py` 隔离工作目录，复制版本化示例/Skill/prompt 资源，并向子进程传递项目 import 路径，避免测试读写真实 config/data。

PC 浏览器验证使用本机 Chromium、模拟模型与临时 localhost fixture，覆盖 Chat/Session、刷新持久化、权限、任务与设置以及 1024/1440/1920 宽度。外部服务凭据和真实 API 不参与该验证。

历史 Step 设计文档继续保留为演进记录，不能作为当前内部 API 的使用指南。

## 本次验收范围

后端测试使用临时配置/数据库、模拟模型与 HTTP fixture，新增覆盖统一结果限制、每模型上下文、循环内压缩、限额进展保存、精确楼号、幂等反应、Shell 独立环境和进程清理。PC Chrome fixture 验证 1024/1440/1920 的模型/Runtime 保存及 Runtime 加载失败与 Retry，没有 pageerror。真实论坛 include_raw/Retort 部署行为与 Windows/macOS 进程生命周期仍需相应环境验证，不使用真实账户进行写操作。

Runtime 页面直接展示工具调用次数、模型请求次数、命令超时、运行超时及 Shell，不使用高级折叠。模型的 Max output tokens 位于 Providers，各模型独立配置；默认 50K（50,000），接受整数及十进制 K/M，已有显式值保持不变。加载失败不可保存，保存采用服务器规范返回。旧上下文/截断字段退役，真实文件仅在用户正常保存配置时规范化。max_concurrent_runs 仍须重启生效。

## Attachment input and preview

Image and PDF bytes enter native PydanticAI history as BinaryContent. PDF inputs
are attempted without a separate model capability flag; provider errors are
surfaced without silently omitting the file. PDF files have a 32 MiB input cap.
Office documents are stored and downloadable but have no built-in parser.

Previews do not call a model: images use img, PDF uses the browser/Qt WebEngine
viewer, and text uses a bounded source view with explicit-language highlighting.
Text preview displays at most 200K characters and skips highlighting above 50K.
There is no document parsing queue, OCR backend or parsed preview API.

Attachment HTTP routes require an existing typed conversation owner. Storage
IDs are single validated components; owner directories, indexes, lock files
and attachment payloads reject symlinks. New payloads use opaque ID-only names,
while existing ID_filename payloads remain readable without migration. Only
PDF-signature content and verified PNG/JPEG/GIF/WebP files render inline;
other files download as octet-stream with nosniff and an attachment-only CSP.
Text preview still reads original bytes and escapes source in the existing UI.

Gateway serves pages and API on one origin and exposes no permissive CORS.
The browser access middleware validates exact Host names and rejects foreign
Origin/fetch-site requests before route handlers run. Top-level GET navigation
back from external login remains allowed; Qt native cookie capture and Python
provider/integration requests are unaffected. WebServer defaults to loopback;
personal remote access uses an SSH local forward. Explicit proxy hostnames use
SJTUCLAW_ALLOWED_HOSTS; public deployment still requires authentication at the
proxy and a backend port inaccessible to untrusted network clients. These
HTTP checks do not provide OS isolation against local filesystem races.

Canvas API、下载、分页及上传确认通过统一请求 hook 检查每次请求（含重定向）。Bearer token 仅发送到配置的精确 HTTPS origin；外部存储地址和 HTTP 降级请求匿名访问，上传客户端继续不携带 Canvas 凭据。

## Run presentation (Chat and Session)

The shared runner emits run lifecycle and model response boundaries. Completed
native messages carry display-only run metadata (ID, UTC start, monotonic elapsed
milliseconds, terminal status); the final response also identifies its final
output. Canonical ThinkingPart and tool protocol parts are retained unchanged.
The UI retains the run lifecycle status, groups commentary and tools by run,
then collapses the process at completion while keeping final output, generated
images and errors visible. Approval and ask-user controls stay outside this group.
Elapsed time includes waiting for interactions. Durations display at most two
adjacent units (seconds; minutes/seconds; hours/minutes; days/hours). Legacy
history without run metadata keeps its existing presentation; no timing is guessed.

Bounded tool results retain a compact truncation status in the UI. Approval
excerpts expose expand/collapse controls for the complete proposed operation;
attachment copies identify their source file. Long assistant messages render an
initial 600K characters and expose further chunks on demand; copying retains the
full original text. Text attachment previews keep their 200K display budget and
label partial copies as displayed content. No explanatory limit paragraphs are
shown. Command results retain blocked compaction status, actionable record IDs,
nonzero skill resource counts and skill invocation sources.

## Session file tools

Core file operations are run_command, read_file, write_file and edit_file.
Directory listing and search use shell commands; list_dir/search_file/create_file/
overwrite_file are no longer registered. General workspace/time utilities and
attachment tools retain their separate purposes.

read_file uses a 1-based offset and optional line-count limit, returns unprefixed
UTF-8 text, actual line range, eof and next_offset. It respects the shared 20K
serialized-content budget and stops on whole lines. A selected range alone is
not truncation. Oversized individual lines require shell inspection.

write_file creates or fully overwrites a file and creates parent directories.
edit_file accepts a nonempty edits array with old_text/new_text. Every original
region must be unique and non-overlapping; all edits are checked before one
atomic write. Existing BOM, unchanged line endings, tabs and file mode are
preserved. Same-path tool commits are serialized and compare the original bytes;
approval is bound to the reviewed path/content fingerprint. External shell writes
are detected on recheck, but this is not a cross-process filesystem transaction.
Old tool names have no aliases; existing rules using those names are not migrated.


## Desktop sign-in lifecycle

Authentication retains site cards and status pills, with status, site identity
and Sign in aligned in one row. API-key inputs expand on demand. Recheck probes
stored credentials; mere configuration does not claim a verified sign-in.
Desktop browser sign-in uses one shared-profile child window; Show window raises
it, Cancel closes it, and finished windows release their references. The SPA
never replaces itself with a third-party login page or iframe fallback.

Finish requests validation, rather than declaring success. Page loads and cookie
updates also schedule checks. Network probes run in daemon workers and report
through a queued Qt signal; snapshot/generation checks discard superseded or
cancelled results before persistence. Only a validated capture completes an
explicit login, including unchanged credentials. Failures retain the window and
allow retry. Background revalidation remains silent. The native window has no
static instructional paragraph; its completion control is labeled Finish.

SJTU 凭据验证在存储锁外进行；Gateway 和桌面 Cookie 捕获随后共同通过 SjtuConfig 的 jsonFileLock/atomicWriteJson 入口，只合并目标站点的新凭据。验证前读取的整份快照不能覆盖其他站点在等待期间保存的登录状态。


Shuiyuan uses the same Accounts cards, with a real external authorization
link and an inline encrypted-response form. The Gateway owns `ShuiyuanAuth`: RSA private keys and nonce remain in process memory;
independent request ids expire and are removed after ten minutes. Cancelled,
expired and successfully consumed requests cannot save credentials. Verification
uses a fresh `/session/current.json` request with `User-Api-Key` and, when
available, `User-Api-Client-Id`. Only a nonempty current username permits saving;
responses never return keys or account details. Transient Recheck failures retain
the last verified state and expose a short error instead of claiming expiry.

Settings saves atomically, preserving unrelated Shuiyuan settings and the old
credentials on validation or activation failure. `reloadShuiyuan` prepares the
client/workflow before publishing both together; subsequent Chat and Session
runs pick them up through their existing eager/deferred policies. Each run takes
a workflow-registry snapshot, so reauthorization retains the old client for
already assembled runs. Shuiyuan sign-in is managed entirely through Settings;
there is no standalone authorization application.


## Harness tool exposure and loading

Native function tools declare `metadata.modes` (`chat`/`session`) alongside
implementation; `metadata.enabled=false` retains an implementation without
exposing it. Missing/invalid exposure metadata and duplicate visible names fail
assembly. `ToolProfiles.buildHarnessToolsets` is the shared path for Gateway and
direct runner calls. Runtime wiring still owns dependencies and client enablement;
PydanticAI still owns schemas, execution, ToolSearch and deferred interactions.

Chat exposes its permitted business schemas directly. All Session business
toolsets, including workspace, skills, attachments and ask_user, use native
deferred loading. Visibility/restrictions are filtered before the deferred index
is built. Caller restrictions can only narrow profile visibility; unsupported-tool
models receive neither business tools nor a discovery surface. A ready attachment
service keeps read_attachment discoverable even when its file list is empty.
MCP is a trusted Session-only group, regardless of external metadata; filtering
and policy use final prefixed names, while transport calls retain upstream names.
Its policy reads the same task-local permission binding as native tools, so
permission changes during a run also apply to subsequent MCP calls.

The Gateway has no separate CHAT_TOOL_NAMES allow-list, factories no longer use
include_writes/include_images exposure switches, and the runner has no disabled
name pop-list. create_shuiyuan_topic and check_shuiyuan_replies are disabled by
metadata in both modes. ToolSearch protocol returns bypass the business
truncated/content envelope, retaining native ToolSearchReturnPart and schema
availability semantics. Business results keep the normal character budget.


## Desktop main-page navigation and zoom

The main Qt view uses AppWebPage; the SSO login window continues to use a
separate ordinary QWebEnginePage. User-clicked HTTP(S) links, including new-window,
modified-click and context-menu paths, are handed to QDesktopServices.openUrl.
The main document never navigates to external sites or same-origin API responses.
Automatic external redirects/popups and custom protocols are not launched. App
reloads, completion callbacks and same-document anchors remain usable.

Controlled attachment/download links use the native save dialog. Inline preview
frames retain their own navigation/rendering, and web links clicked within them
use the same external-browser path. Failure to request an OS launch produces only
a short error; successful requests add no notice. No platform shell command is
used. Ordinary WebServer links open in a separate browser tab with noopener and
noreferrer; controlled downloads and anchors retain their existing flows.

A main-frame-only document script cancels zoom wheel/keyboard defaults and
synthetic link clicks. The main page also restores zoomFactor to 1.0. Preview
subframes and the independent login window do not receive this script. Browser
zoom in a standalone WebServer remains a browser setting.

Validation uses mock Qt navigation/download objects and intercepted Chromium
pages. A local Xvfb WebEngine smoke attempt aborted during test-profile creation,
before AppWebPage was constructed; full native-renderer and Windows/macOS default
browser launch behavior were not verified in this environment.

## PC interface styles

`index.html` only loads the frontend assets. Foundation/detail rules live in
`app.css`; `chatgpt.css` owns the shared tokens, controls and active layouts.
Superseded declarations and unsupported small-screen layouts are removed rather
than appended as another override. The CSS redefinition budget is capped at 300.

The main pane is an inline-size container. Conversation and composer both use
the same maximum 768px column relative to it, including when the scroll pane
reserves scrollbar gutters. Chat and Session share textarea growth limits and
compact-width measurement, keeping IME drafts uncontrolled.

Settings separate the scrollable pane from a fixed footer. Each form retains
its own state and saves through `SettingsSaveRow`, which portals its actions
into that footer. Account credentials remain per-card operations. Ordinary,
compact and icon controls share dimensions and states; monospace fields change
only their font. Task, approval and ask-user surfaces use the same neutral
palette and preserve their existing lifecycle behavior.

## UI language and display descriptors

The shared en/zh_CN/zh_TW catalogs cover product controls, accessible names,
validation, task schedules, permission labels and native desktop dialogs.
`accept_edits` remains the machine value; its Simplified Chinese label is 允许编辑.
Dates and weekday names use the selected UI locale rather than the browser's
language; timezone and command/Cron/Token input syntax retain their existing
semantics. User/model content, tool schemas/results, filenames, IDs and existing
conversation titles remain original data.

`agent.UserMessages.LocalizedText` retains an original diagnostic string with a
language-neutral code/params descriptor. HTTP error handlers and command/event
serializers expose descriptors explicitly; the frontend renders them using its
own locale. Unknown SDK prose falls back to the localized action error, while
original diagnostics remain available in the response/history. Request-validation
responses omit submitted values. No process-global UI language changes the agent
or another browser window.

Program-generated native error responses carry `metadata.error_ui`; HistoryCodec
projects it once to `ui_message` without rewriting TextPart content. New task-run
records similarly retain raw error/reply and optional display descriptors. Old
records without descriptors remain unchanged. Approval risks and compact command
resource summaries use the same descriptors; raw commands, diffs, memory content,
Skill documentation and task output never pass through automatic translation.


## First-run configuration

`ensureDefaultConfigs` runs before backend initialization. It copies only missing
runtime.json and soul.md from the versioned examples, using a per-file lock and
atomic writes. Existing files, malformed files and symlinks are never replaced.
A missing models.json produces an empty in-memory catalog (default=null,
providers={}); it does not create a file, provider, API key or model. UI/API
configuration remains available and sending is disabled until a model is chosen.
The first Providers save persists the validated catalog and updates the live
runtime; no restart or user-history rewrite is needed.

Optional integration settings remain absent/disabled until explicitly configured;
permissions, desktop/UI and workflow preferences retain their existing defaults
and save-on-change behavior. In particular, startup never copies demonstration
permission rules, enables the SJTU portal, starts example MCP servers or loads a
ComfyUI example workflow. Shuiyuan files that exist but contain invalid JSON,
wrong field types or invalid avatar sizes now raise a configuration error rather
than silently losing the configured identity. These failures never rewrite files.
