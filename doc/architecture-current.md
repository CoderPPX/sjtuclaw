# 当前核心架构（2026-10-17）

支持 PC 浏览器与 Qt WebGUI。CLI 已移除；pet/feishu 源码保留，不提供新版接口兼容性保证，不检查它们的运行兼容性。移动端不属于验收范围。

## 单一执行与数据链

`PC WebGUI → Gateway → PydanticConversationRunner → PydanticAI native models/toolsets → SQLite repository`。

Scheduler 与手动压缩使用同一 runner/owner/workspace 互斥边界。调度器在 FastAPI lifespan 中绑定事件循环、启动/停止，不保留同步 AgentRuntime 或额外 standalone loop。

`ConversationRecord` 包含 typed owner、固定 workspace、模型/审批选择、完整原生 history、summary、原生消息索引的 compacted_up_to、已展示附件与 Skill usage。`ConversationService` 直接操作 repository，没有 legacy JSON 写入、对象缓存或 global current owner。当前浏览对象由前端明确选择。

`HistoryCodec` 序列化原生 provider messages，单向生成文本/工具/图片/错误 UI 卡片。未显示的能力加载/可见性/provider metadata 仍保留在原生 history。错误用 metadata 标记，不用文本 sentinel。持久化前不会把原生 history 转成旧消息类。

## 上下文、模型和并发

ContextBuilder 生成原生 scaffold。RuntimeCapability 在每次 provider 请求前计算当前模型的输入预算，并只修改 provider 请求视图；图运行状态与 repository 保留原始 native messages。压缩以完整 turn 或已完成的工具组推进游标，保留近期调用/返回配对；已归档的工具加载协议在请求视图中重放。请求副本复用 PydanticAI 的原生历史清理（修复中断调用）与 model.prepare_messages；为该内部 helper 将实际已验证版本固定为 2.32.1，升级需回归协议测试。capture_run_messages 在失败、取消和限额退出时保留进展。自动与手动压缩复用 CompactionManager。

模型配置含 context_size（默认/上限 1,000,000）与 compaction_threshold（默认 900,000，小窗口缺省按 90%）。支持十进制 K/M；max_tokens 是独立输出预留。有效输入预算还预留内部安全余量。辅助摘要按 run 绑定的 catalog snapshot 执行，独立 90 秒请求超时及最多 16 段，usage 在 runs.usage_json 的 auxiliary 中记录，尚不合并进主 RunUsage 的硬 token cap。

ToolResultPolicy 对业务结果统一交付 `{truncated, content}`；文本最多 20,000 Unicode 字符，JSON payload 采用合法结构前缀裁剪，超限截尾。BinaryContent 和工具加载协议保留原生格式；不再按历史工具数量二次截断，不新增通用结果读取工具。SSE/history 卡片使用同一 JSON 结果，旧历史继续可读。

每次运行绑定一次 model catalog context；后续工具、视觉判断和辅助请求使用该请求快照。tools/vision 声明分别控制能力暴露和图片输入。原生 RunUsage 跨 deferred 续跑累积，避免审批后重置预算。

同一 owner 与同一 Session workspace 串行，不同 owner/workspace 可并发。版本冲突仅可合并没有改变历史的 metadata 更新；不覆盖另一进程产生的新历史。最终 done 事件在历史成功保存之后发出。

## 权限与交互

`PermissionPolicy` 做执行决定，`PermissionRules` 管理模式和 allow/deny 规则（持久化成功后才发布新规则）。外部写、workspace 写与 shell 继续保留既有策略，不借清理改变 rule scope/审批优先级。

`InteractionBroker` 的 pending 项绑定 owner_type、owner_id、run_id、tool_call_id；Gateway 只回答相应类型、仍在 pending 的项目。问题答案校验 options/allow_chat，重复提交不再次执行。repository 记录问题、审批、决议和运行终态；run 结束清理未完成 interaction，不再使用 JSON polling/input() transport。

旧 Tool、ToolRegistry、ToolExecutor、同步 provider adapters 与重复 ShellManager 已删除。原子能力由 async native toolsets 提供，集成客户端保留；Skill script 执行独立经过 shell 授权。

## 命令与路径

CommandExecutor 统一 Shell/Skill argv 的异步进程监督，无 ShellManager、new_shell 或 cwd/env 状态文件。run_command(command, workdir=".", timeout=None) 每次独立执行；cd/export/venv 激活只在本次调用有效。相对目录固定基于 Session workspace；绝对路径按模式检查。命令默认 60 秒，严格 1..3600 秒，stdout/stderr 共用有界前缀预算；超时保留部分输出。

普通文件工具与命令 workdir 的真实路径在非 Full 模式内限定 workspace；Full 允许外部路径，仍受 OS 权限约束。Skill 内部资源始终限定 Skill 目录。审批显示实际目录、Shell、超时，执行前刷新 owner 权限模式。未启用 OS sandbox，cwd 参数限制不约束任意命令的文件/网络访问。

POSIX 使用独立进程组 TERM/grace/KILL，Windows 使用 kill-on-close Job Object。Windows/macOS 未在本机实测；Windows 创建进程到加入 Job 之间存在短窗口，主动脱离进程组的 daemon 不在无 sandbox 的清理保证内。不同 Session 访问同一外部目录不增加路径锁。真实 data/shells 保留，运行期不读取或恢复。

## 水源工具

模型使用 topic_id+post_number（URL 尾号，允许编号空洞）；post_id 仅内部使用，visible_floor 删除。精读批量最多 20 个 post_numbers，去重保序并返回 missing_post_numbers；正文名 content，源正文缺失时明确 HTML fallback。username/name 始终存在。回复默认 post_number=1，显式不存在的目标报错；无隐式 read→reply target。骰子、附件追加与签名保留。

点赞/表情确保添加，已存在与新增统一 succeeded；本进程串行，toggle 超时先核实，不盲目重发。不承诺与网页并发操作的分布式原子性。create_shuiyuan_topic/check_shuiyuan_replies 保留实现，Chat/Session/Scheduler 均不加载。

## 保留数据的迁移

`LegacyMigration` 只处理历史文件与 schema v1 数据，不作为执行 fallback。旧 JSON 消息导入原生 history，压缩游标按原生消息映射并向完整 turn 边界取整；原文件不删除。schema v1 SQLite 的旧游标与错误 sentinel 原子升级到 v2，重复初始化不重复转换。tombstone 防止已删除会话被旧文件重新导入。

## 验证与历史测试

删除针对已移除实现的测试/CLI 测试；混合测试保留仍有效的集成客户端、配置、协议和算法断言。新 native suites 覆盖实际 runner、history、压缩、迁移、权限规则、交互、并发、CRUD 与 SSE；完整 bootstrap 也以临时配置和模拟模型验证。retained pet/feishu 测试位于 tests/deprecated。

`scripts/test-backend.py` 隔离工作目录，复制版本化示例/Skill/prompt 资源，并向子进程传递项目 import 路径，避免测试读写真实 config/data。

PC 浏览器验证使用本机 Chromium、模拟模型与临时 localhost fixture，覆盖 Chat/Session、刷新持久化、权限、任务与设置以及 1024/1440/1920 宽度。外部服务凭据和真实 API 不参与该验证。

历史 Step 设计文档继续保留为演进记录，不能作为当前内部 API 的使用指南。

## 本次验收范围

后端测试使用临时配置/数据库、模拟模型与 HTTP fixture，新增覆盖统一结果限制、每模型上下文、循环内压缩、限额进展保存、精确楼号、幂等反应、Shell 独立环境和进程清理。PC Chrome fixture 验证 1024/1440/1920 的模型/Runtime 保存及 Runtime 加载失败与 Retry，没有 pageerror。真实论坛 include_raw/Retort 部署行为与 Windows/macOS 进程生命周期仍需相应环境验证，不使用真实账户进行写操作。

Runtime 页面只保留常用执行次数与命令默认超时；高级提供请求次数、运行超时及 Shell。加载失败不可保存，保存采用服务器规范返回。旧上下文/截断字段退役，真实文件仅在用户正常保存配置时规范化。max_concurrent_runs 仍须重启生效。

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
