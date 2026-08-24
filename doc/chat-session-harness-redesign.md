# Chat / Session Harness 重构方案

状态：架构调研与迁移设计

本文件记录 Chat / Session Agent architecture 的问题、目标边界、推荐方案、迁移顺序和测试计划。

本方案只描述架构方向，不代表本文件创建时已经完成实现。

## 1. Executive Summary

项目层最终只保留三个 Agent 相关核心概念：

```text
Harness
├── Tool
└── Skill
```

- Harness 表示 Agent 的产品环境和默认能力边界。
- Tool 表示具有明确输入、输出、权限和副作用语义的原子动作。
- Skill 表示可复用的方法、领域流程或任务策略。
- PydanticAI 的 Agent、FunctionToolset、Capability、Deferred 和 Tool Search 只作为实现手段，不作为项目 domain abstraction。

推荐保留两个长期存在的 Harness profile：

```text
ChatHarness
SessionHarness
```

两者共享 provider、history、streaming、approval、repository 和 runtime，但拥有不同的稳定 instructions、core tools 和可选能力 catalog。

最终方向：

1. Chat 是 campus-life general agent，默认 prompt 和工具表面很小，可以自动发现校园工具。
2. Session 是 coding agent，默认只暴露 coding core tools。
3. 普通 Shuiyuan 查询直接使用 Shuiyuan Tools，不再要求加载 `shuiyuan` Skill。
4. `shuiyuan-deepsearch` 保留为 Skill，但只描述深度研究策略，不重复普通 Shuiyuan Tool 文档。
5. 本阶段保持现有 approval 语义不变，包括 `select_skill` 的现有 approval 行为。
6. 新增的只读 culture Tool 不需要 approval；其他既有 Tool 的 approval 行为不改。
7. PydanticAI 原生 history 必须成为 deferred capability 状态的持久化真相。
8. 新的 native `search_file` / filesystem search primitive 暂时不实现，记录为 TODO。

## 2. 当前实际架构

### 2.1 生产请求链路

```text
React / FastAPI / CLI / Feishu / Desktop
                 │
                 ▼
GatewayServer / Router
                 │
                 ▼
PydanticConversationRunner.runStream()
                 │
                 ├── load Chat / Session owner
                 ├── RunRegistry owner/workspace lease
                 ├── ContextBuilder.build()
                 ├── legacy message → PydanticAI history
                 ├── owner_type-specific toolset construction
                 ├── model/provider resolution
                 ├── Agent.run_stream_events()
                 ├── FunctionToolCallEvent / FunctionToolResultEvent
                 ├── DeferredToolRequests
                 └── persistence / SSE events
```

关键代码：

- Gateway wiring：`app/runtime/__init__.py:98`
- Gateway request：`gateway/GatewayServer.py:176`
- Runner：`agent/runtime/ConversationRunner.py:124`
- PydanticAI invocation：`agent/runtime/ConversationRunner.py:344`
- Prompt assembly：`agent/context/ContextBuilder.py:145`

### 2.2 当前 prompt assembly

`ContextBuilder.build()` 当前构造：

```text
system_prompt.md
soul.md
Session Skill index
global Memory
Attachment manifest
selected Skill 全文
Summary
未压缩 conversation history
```

随后 `ConversationRunner` 将所有 `SystemMessage` 拼成一个 runtime `instructions` 字符串。

当前没有将稳定 instructions、动态运行状态、Skill 正文和 summary 分成独立边界。

### 2.3 Chat 当前行为

当前 Chat：

- `include_skills=False`；
- 不创建 workspace toolset；
- 不创建 Skill toolset；
- 使用 Gateway 中硬编码的 allow-list；
- `ChatRequest` 禁止显式 `skill`；
- allow-list 没有 `run_workflow`；
- 如果 Canvas/Shuiyuan 已配置，会直接暴露大量外部 Tool schema。

因此当前 Chat：

- 没有 Skill catalog；
- 不能自动加载 `shuiyuan-deepsearch`；
- 不能调用 DeepSearch workflow；
- 简单 Shuiyuan 查询只能依赖常驻的 Shuiyuan Tool schema。

### 2.4 Session 当前行为

当前 Session 会创建：

- workspace tools；
- Skill tools；
- attachment workspace tools；
- `ask_user`；
- `run_workflow`；
- Canvas tools；
- Shuiyuan tools；
- MCP toolsets。

Session 是当前唯一真正支持 Skill index 和 `select_skill` 的 owner 类型。

## 3. 已确认的问题

### 3.1 Chat 不能自动发现 Skill 或 DeepSearch

这是已确认的生产行为：

- Chat 不注入 Skill index；
- Chat 不注册 `AsyncSkillToolset`；
- Chat allow-list 排除了 `run_workflow`；
- Chat API 还禁止显式指定 Skill。

这与 Chat 应该能够自然使用校园工具和深度研究 Skill 的产品方向不一致。

### 3.2 PydanticAI history 经过 legacy round-trip

当前 runner 将 PydanticAI history 转换成旧的 `BaseMessage`，保存时又转换回 PydanticAI history。

当前 codec 只识别：

- `SystemPromptPart`；
- `UserPromptPart`；
- `ToolReturnPart`；
- `TextPart`；
- `ToolCallPart`。

它没有保留：

- `LoadCapabilityCallPart`；
- `LoadCapabilityReturnPart`；
- `ToolAvailabilityDeltaPart`。

因此在 history canonicalization 完成前，不能依赖 PydanticAI deferred capability 来恢复 Skill 和 Tool availability。

### 3.3 selected Skill 是 transient state

`Session.selectedSkill` 明确是 transient。

重启后：

- active Skill 丢失；
- repository 只保留 `skill_usage`；
- ContextBuilder 无法恢复先前加载的 Skill。

### 3.4 Pydantic runner 没有自动 compaction

`PydanticConversationRunner.runStream()` 不调用 `compactIfNeeded()`。

Compaction 当前主要存在于：

- 旧 `AgentRuntime`；
- 手动 `/compact` 命令。

而 `compactOwner()` 传入的 tool definitions 为空，不能准确估算当前 PydanticAI Tool schema 成本。

### 3.5 新旧 Agent Runtime 同时存在

生产入口主要使用 `PydanticConversationRunner`，但以下旧基础设施仍存在：

- `agent/runtime/AgentRuntime.py`；
- `agent/tools/ToolRegistry.py`；
- `agent/tools/ToolDefinition.py`；
- `agent/tools/ToolExecutor.py`；
- `agent/tools/WorkspaceTools.py`；
- 旧 Skill approval gate。

这导致两套 Tool model、两套 approval 语义和两套 filesystem search 实现并存。

旧实现目前主要由历史测试和兼容入口使用，后续应在生产路径稳定后删除。

### 3.6 新的 search 实现功能弱于旧实现

生产 Pydantic Tool 的 `search_file` 当前使用 `Path.rglob()`，相比旧 `WorkspaceTools.SearchFileTool` 缺少：

- glob 参数；
- binary extension 过滤；
- max-files 限制；
- per-file size limit；
- 结构化 result；
- 明确的 symlink entry 检查。

旧实现已经包含 `_SKIP_DIRS`、`_BINARY_EXT`、regex、glob、行号、输出截断和 symlink 跳过逻辑，可以作为后续实现参考。

### 3.7 Skill script execution 缺少明确 approval gate

新的 `run_skill_script` 可以执行 Python、Shell 和 JavaScript，但当前没有完整调用 `PermissionPolicy` / `ApprovalRequired`。

Skill loading 本身没有副作用，但执行 script 是 Tool action，必须独立进行 authorization 和 approval。

### 3.8 Skill loading 仍然被当作 approval boundary

新的 `select_skill` Tool 仍然对 Skill selection 调用 permission policy。

旧 `AgentRuntime` 也保留 `_gateSkillUse()`。

本阶段不移除 Skill approval；后续如要调整，必须单独设计迁移和兼容策略。

## 4. 当前基线

当前本地环境：

```text
pydantic-ai-slim: 2.31.0
pydantic-ai-harness: 未安装
```

当前使用的 provider profile：

```text
Anthropic Messages compatible
OpenAI Chat compatible
```

当前本地配置已配置 Canvas 和 Shuiyuan；MCP 配置文件不存在。

使用项目 `TokenEstimator` 测量，且不包含 user message、历史、summary 和附件正文：

| 场景 | Prompt scaffold | Tool schema | 合计 |
|---|---:|---:|---:|
| Chat，无 selected Skill | 1053 | 1218 / 20 tools | 2271 |
| Session，普通 coding | 1244 | 2521 / 40 tools | 3765 |
| Session + `shuiyuan-deepsearch` | 2948 | 2521 / 40 tools | 5469 |
| Chat，简单 Shuiyuan | 1053 | 1218 / 20 tools | 2271 |
| Chat，DeepSearch | 当前不支持 | — | — |

其中：

- `system_prompt.md` 约 994 tokens；
- `soul.md` 约 48 tokens；
- Session Skill index 约 186 tokens；
- `shuiyuan` Skill 约 1492 tokens；
- `shuiyuan-deepsearch` Skill 约 1699 tokens。

这些是项目估算值，不是 provider 精确 tokenizer 结果。

## 5. 目标 Mental Model

### 5.1 Harness

Harness 表示 Agent 的产品环境，负责：

- stable instructions；
- core Tools；
- Skill catalog；
- optional Tool/Skill 的加载策略；
- Chat/Session 产品边界。

Harness 不负责 persistence、approval store、provider client 或 UI protocol。

### 5.2 Tool

Tool 是具有明确输入、输出、执行语义、authorization 和 side effect 的原子动作。

Tool 自己描述：

- schema；
- docstring；
- 参数限制；
- 结果格式；
- authorization；
- approval 条件。

global system prompt 不再重复 Tool 文档。

### 5.3 Skill

Skill 是可复用的方法或流程，负责：

- 适用场景；
- workflow/procedure；
- 输出格式；
- required model-facing tools；
- optional resources。

Skill 不负责：

- credential；
- 外部服务 identity；
- approval；
- Tool 执行；
- workspace containment。

复杂 Workflow 可以继续作为 Skill/Tool 的内部实现，但不作为项目层第四个 Agent abstraction。

## 6. ChatHarness 方案

### 6.1 Stable instructions

Chat stable instructions 只保留：

```text
你是校园生活与通用问答助手。
使用中文，保持准确、简洁。
需要外部事实时使用 Tool。
不要把未执行的动作说成已完成。
无法确认时明确说明。
```

不放入：

- Canvas 长篇规则；
- Shuiyuan 参数手册；
- 文件操作教程；
- 全部附件规则；
- 全部工具列表。

### 6.2 Core tools

默认 core：

- `ask_user`；
- 有附件时的 `read_attachment`。

普通 Chat 不默认携带 workspace、shell、edit 或全量外部 Tool schema。

### 6.3 Optional tools

建议使用 provider-neutral deferred bundle：

```text
ChatHarness
├── core: ask_user / read_attachment
├── deferred: shuiyuan-read
├── deferred: shuiyuan-write
├── deferred: canvas-read
├── deferred: canvas-write
└── deferred Skills
```

初始只暴露简短 catalog，不发送全部 schema。

### 6.4 Chat Skill

当前只保留并支持：

- `shuiyuan-deepsearch`。

`course-report`、`material-summary` 和 `presentation-outline` 已作为 demo Skill 从生产目录删除。

## 7. SessionHarness 方案

### 7.1 Stable instructions

```text
你是 coding agent。
当前 Session 绑定一个不可变 Workspace。
优先阅读和搜索现有代码，再进行修改。
所有路径必须相对于当前 Workspace。
修改和 Shell 执行遵循具体 Tool 的权限与 approval 结果。
```

### 7.2 推荐 core operations

```text
read
search
find
create
overwrite
edit
shell
ask_user
```

迁移期继续保留兼容名称：

```text
read_file
search_file
create_file
overwrite_file
edit_file
run_command
ask_user
```

### 7.3 Tool 判断

- `get_workspace`：不作为 core，可改为内部状态。
- `current_time`：移出 coding core。
- `new_shell`：改为 `run_command` 第一次调用时 lazy initialize。
- `list_dir`：并入 `find`，不保留为独立 core primitive。
- `create_file`、`overwrite_file`、`edit_file`：保留独立语义，不强行合并。
- attachment、Canvas、Shuiyuan、MCP：全部 deferred 或按上下文加载。

## 8. Search 设计

### TODO：新的 native `search_file` 暂不实现

本次只记录目标，不修改当前 `search_file` 实现。

TODO 内容：

- 将搜索从 shell wrapper 变成独立 Python filesystem primitive；
- 统一新旧 `search_file` 实现；
- 增加 filename/path search；
- 增加 glob/path scope；
- 增加 binary、file-size、max-files、max-results 限制；
- 对每个 filesystem entry 做 symlink containment 检查；
- 返回结构化 bounded result；
- 保持 Agent-facing API 稳定。

### 8.1 推荐保留两个 primitive

推荐保留：

```python
search(
    query: str,
    path: str = "",
    include_glob: str | None = None,
    regex: bool = False,
    max_results: int = 100,
    max_files: int = 10000,
)

find(
    pattern: str = "**/*",
    path: str = "",
    kind: Literal["file", "directory", "any"] = "file",
    max_results: int = 200,
)
```

理由：

- 内容搜索和路径发现是两个不同意图；
- 将二者合并为 `mode=content/path` 会增加模型参数选择负担；
- `find` 可以覆盖当前 `list_dir` 的目录发现用途；
- 两个 Tool 仍然比 `list_dir + search_file + 未来 find_file` 更少。

### 8.2 安全规则

复用当前 `PathResolver` 和旧 search 的安全逻辑：

- root 必须来自 Session Workspace；
- `..` 和绝对路径拒绝；
- 每个 entry 使用 realpath/resolve 做 containment；
- symlink 指向 Workspace 外部时拒绝或跳过；
- 跳过 `.git`、`node_modules`、缓存和构建目录；
- 跳过已知 binary extension；
- 限制单文件大小、扫描文件数量和结果数量；
- 结果包含相对路径、行号和截断状态。

当前仓库没有可复用的 gitignore parser。第一版不引入额外大型依赖，只使用现有安全 ignore 集合；`.gitignore` 完整语义另行评估。

## 9. Tool inventory 与推荐变化

### Workspace

```text
get_workspace       → 移出 core
current_time        → 移出 coding core
list_dir            → 合并进 find
read_file           → 保留，最终概念名 read
search_file         → TODO，暂不实现新的 native 版本
create_file         → 保留
overwrite_file      → 保留
edit_file           → 保留
new_shell           → 移为内部 lifecycle
run_command         → 保留，最终概念名 shell
```

### Shuiyuan culture

```text
read_shuiyuan_culture → Chat 直接暴露的本地只读 Tool
```

该 Tool 从 `skills/shuiyuan/references/culture-guide.md` 按关键词返回有长度限制的相关片段，不把完整文化指南常驻 prompt，也不改变现有 approval 语义。

### Attachments

```text
read_attachment             → 按附件条件暴露
copy_attachment_to_workspace → Session deferred
create_download             → Session deferred
```

### Interaction / Workflow

```text
ask_user       → 保留 core interaction Tool
run_workflow   → 保留为低频 deferred Tool
```

### Skill resources

```text
select_skill        → 本阶段保留，approval 语义不变
read_skill_resource → Skill loaded 后按需暴露
run_skill_script    → Skill loaded 后暴露，补齐 authorization/approval
```

### Canvas

```text
canvas_list_courses
canvas_list_assignments
canvas_get_assignment_detail
canvas_extract_assignment_links
canvas_list_announcements
canvas_list_quizzes
canvas_get_todo
canvas_list_files
canvas_get_course_updates
    → canvas-read deferred

canvas_download_file
canvas_upload_submission_file
canvas_submit_assignment
    → canvas-write deferred，具体 Tool approval
```

### Shuiyuan

```text
search_shuiyuan
get_shuiyuan_user
check_shuiyuan_replies
read_shuiyuan_topic
read_shuiyuan_posts
    → shuiyuan-read deferred

like_shuiyuan_post
react_shuiyuan_post
create_shuiyuan_topic
reply_shuiyuan
    → shuiyuan-write deferred，具体 Tool approval

extract_shuiyuan_images
    → attachment mutation，单独分类
```

### MCP

保留 PydanticAI MCP toolset，按 server/Tool 数量决定是否 deferred，不让 MCP server 成为项目层核心概念。

## 10. Skill inventory 与推荐变化

| Skill | 当前判断 | 推荐 |
|---|---|---|
| `course-report` | demo workflow，已从生产 Skill 目录删除 | 不再作为生产 Skill |
| `material-summary` | demo workflow，已从生产 Skill 目录删除 | 不再作为生产 Skill |
| `presentation-outline` | demo workflow，已从生产 Skill 目录删除 | 不再作为生产 Skill |
| `shuiyuan` | Tool 使用手册，不是复杂 workflow；`SKILL.md` 已删除 | 保留 culture reference，使用 `read_shuiyuan_culture` Tool |
| `shuiyuan-deepsearch` | 真正多阶段研究流程 | 保留并压缩，依赖 `run_workflow` |

### 10.1 required_tools

`required_tools` 只记录稳定的 model-facing Tool name，不记录 provider id、toolset id 或 Integration name。

示例：

```yaml
name: shuiyuan-deepsearch
required_tools:
  - run_workflow
```

`ShuiyuanDeepSearchWorkflow` 内部调用 client 的 `search/readTopic/readPosts/getUser` 属于实现依赖，不与模型-facing required_tools 混合。

### 10.2 Skill load 行为

```text
Skill catalog
    │
    ▼
model loads Skill
    │
    ▼
runtime verifies required_tools
    │
    ▼
PydanticAI exposes required Tools
```

同一个 Tool 被多个 Skill 使用时按稳定 Tool name 去重。

不增加 Skill unload 机制。Skill 一旦在当前 conversation 中加载，就通过 history 保持可恢复状态。

## 11. Shuiyuan 方案

### 11.1 普通 Shuiyuan

普通查询直接使用 deferred `shuiyuan-read` Tools，不加载 `shuiyuan` Skill。

```text
用户请求
→ load shuiyuan-read
→ search_shuiyuan
→ read_shuiyuan_topic / read_shuiyuan_posts
→ 带来源 URL 回复
```

### 11.2 DeepSearch

`shuiyuan-deepsearch` 只保留：

- 研究问题拆分；
- 多角度查询；
- 证据和来源要求；
- 不确定性表达；
- `run_workflow` 使用说明。

以下内容由 workflow/Tool implementation 负责，不再重复放入 Skill：

- topic/post 编号完整手册；
- 并发和 retry 细节；
- read-only operation allow-list；
- evidence record validation；
- synthesis fallback；
- 普通 Shuiyuan Tool 参数说明。

## 12. PydanticAI 实现映射

项目概念与 PydanticAI 实现的映射：

```text
Project Harness
    → long-lived pydantic_ai.Agent
    → static instructions
    → core FunctionToolsets
    → optional deferred capabilities

Project Tool
    → FunctionToolset tool function
    → RunContext deps
    → ApprovalRequired when needed

Project Skill
    → current SkillRegistry metadata/body
    → PydanticAI Capability(defer_loading=True) adapter
```

推荐使用：

- `Agent.instructions`：stable Harness instructions；
- run-level `instructions`：dynamic context；
- `FunctionToolset`：typed Tool registration；
- `FilteredToolset`：owner/profile filtering；
- `PreparedToolset` / `PrepareTools`：必要时的 per-step tool preparation；
- `Capability(defer_loading=True)`：Skill 和 optional Tool bundle；
- `DeferredToolRequests/DeferredToolResults`：approval 和 ask_user continuation；
- `run_stream_events()`：项目 streaming event bridge。

不建议：

- 直接引入 `pydantic-ai-harness`；
- 用 Harness Coder 替换现有 Workspace/approval/runtime；
- 为 PydanticAI 的每一个 class 创建项目 wrapper；
- 把 Capability、Toolset、Deferred 提升为项目 domain abstraction；
- 第一阶段直接依赖 Tool Search 的 provider-native 行为。

当前 `OpenAIChatModel` profile 报告支持 `with_tool_search` / `with_definitions`，但当前 Anthropic Messages profile 报告 `tool_deferral_mode=None`、`tool_addition_mode=None`。因此必须对当前 proxy 做 wire-level smoke test，不能只根据标准 provider 文档推断。

## 13. Prompt cache 与 token 目标

目标拓扑：

```text
stable Harness instructions
    │
dynamic run context
    │
history / current user message
    │
deferred Tool reveal only when needed
```

目标估算：

| 场景 | 目标估算 |
|---|---:|
| Chat 普通首轮 | 250～500 tokens |
| Chat Shuiyuan 首轮 | 300～600 tokens |
| Chat Shuiyuan 加载后 | 700～1200 tokens |
| Session 普通 coding | 900～1300 tokens |
| Session 加载 Shuiyuan | 首轮不变，后续增加约 500～900 tokens |
| DeepSearch Skill | 短策略 + `run_workflow`，不发送普通 Shuiyuan 全文 |

目标不是单纯删文本，而是：

- optional schema 不常驻；
- Skill 正文不每轮重复；
- static prefix 不被 summary/memory/attachment 无谓破坏；
- Chat/Session 不共享错误的工具表面；
- Tool selection 的候选集合更小。

## 14. History / Compaction 方案

### 14.1 Canonical history

让 `ConversationRecord.history` 直接保存 PydanticAI `ModelMessage`，UI 需要时再 projection。

禁止继续依赖：

```text
Pydantic history
→ legacy BaseMessage
→ Pydantic history
```

### 14.2 Loaded Skill state

不再依赖 transient `Session.selectedSkill`。

Skill load/reveal 状态从 canonical history 恢复。

### 14.3 Compaction invariant

Compaction 必须：

- 保留 capability load/reveal 所需的完整 history parts；
- 不删除仍影响 Tool availability 的消息；
- 只压缩普通旧对话和可压缩 Tool result；
- 使用真实 Harness Tool schema 估算；
- 保留最新 in-flight turn；
- abort 后保存 partial history。

## 15. Approval / Authorization 方案

### Approval

Approval 只回答：

```text
这个具体 Tool call 是否需要人确认？
```

保留现有：

- `PermissionPolicy`；
- `ApprovalManager`；
- `InteractionBroker`；
- `ApprovalRequiredEvent`；
- `DeferredToolResults`。

### Authorization

Tool implementation 继续强制：

- Workspace containment；
- attachment ownership；
- credential/client availability；
- workflow allowed operations；
- shell cwd containment；
- resource path validation。

Human approval 不能替代 authorization。

### Approval 分类

无需 approval：

- read/search/find；
- read_attachment；
- Shuiyuan read；
- Canvas read；
- ask_user。

需要 workspace approval：

- create/overwrite/edit；
- shell；
- copy attachment；
- Skill script。

需要 external side-effect approval：

- Shuiyuan like/react/create/reply；
- Canvas upload/submit。

本阶段保持现有 Skill loading/selection approval 语义不变；新增 `read_shuiyuan_culture` 为只读 Tool，不需要 approval。

## 16. 迁移 PR 顺序

### PR 0：Characterization

- 捕获当前 Chat/Session prompt、Tool schema 和行为；
- 不改变生产逻辑；
- 增加 TestModel/FunctionModel wire snapshots。

### PR 1：Harness topology

- 引入 ChatHarness/SessionHarness profile；
- 将 Chat allow-list 从 Gateway 移入 Harness；
- 分离 stable/dynamic instructions；
- 保留现有 Tool 行为。

### PR 2：Canonical Pydantic history

- 消除 history legacy round-trip；
- 保留 capability/deferred history parts；
- UI 单独做 message projection；
- 为 restart/abort/compaction 建立 invariant tests。

### PR 3：Session core cleanup

- 收敛 core Tool；
- `new_shell` 改为内部 lazy lifecycle；
- `list_dir` 规划并入 `find`；
- **新的 native `search_file` 暂不实现，保留 TODO**。

### PR 4：Tool-level approval

- 不修改既有 Skill approval 语义；
- 补齐 Skill script 和 attachment mutation authorization 时，不改变现有 approval mode 判断；
- 保留具体 Tool 的 deferred approval。

### PR 5：Skill cleanup

- 删除 `shuiyuan` Skill；
- 压缩 `shuiyuan-deepsearch`；
- 修正 `course-report` 旧 Tool 名；
- 增加 `required_tools` metadata。

### PR 6：Deferred capability

- 使用 PydanticAI deferred capability；
- 加载 Skill 后 reveal required Tools；
- Chat/Session 分别配置 Shuiyuan/Canvas/MCP optional bundles；
- 做当前两个 proxy 的真实 wire smoke test。

### PR 7：删除 legacy runtime

- 确认生产入口和测试全部迁移后，再删除旧 AgentRuntime、ToolRegistry、ToolDefinition 和重复旧 Tool 实现。

## 17. 测试方案

### Prompt

- Chat ordinary；
- Session ordinary coding；
- Session selected Skill；
- Chat simple Shuiyuan；
- Chat deepsearch；
- attachments；
- summary/memory；
- Canvas/Shuiyuan enabled/disabled；
- Tool count/schema/token estimate。

### Harness

- Chat 不显示 workspace core；
- Session 不显示 optional external schema；
- Chat 可以自动发现 Shuiyuan read；
- Session 需要时可以加载 Shuiyuan；
- DeepSearch Skill 可以加载 `run_workflow`；
- Skill loading/selection 继续遵循现有 approval 语义；新增 culture Tool 为只读，不触发 approval。

### History

```text
load Skill
→ call Tool
→ abort
→ restart
→ compaction
→ continue
```

验证 capability load、Tool availability 和 deferred continuation 都能恢复。

### Security

- `..` traversal；
- absolute path；
- symlink escape；
- binary/large file；
- attachment ownership；
- protected file；
- forged deferred approval；
- Skill script authorization；
- external Tool approval bypass。

### Provider/cache

- TestModel；
- FunctionModel；
- OpenAI Chat profile；
- Anthropic Messages profile；
- 当前 proxy 的实际 request capture；
- stable instruction hash；
- tool schema hash；
- cache telemetry（如果 provider 返回）。

## 18. 最终推荐结构图

```text
Application
├── ChatHarness
│   ├── stable campus instructions
│   ├── ask_user / conditional attachments
│   ├── deferred Shuiyuan / Canvas Tools
│   └── deferred domain Skills
│
└── SessionHarness
    ├── stable coding instructions
    ├── read
    ├── search        # 新实现暂不做，保留现有 TODO
    ├── find
    ├── create
    ├── overwrite
    ├── edit
    ├── shell
    ├── ask_user
    └── deferred optional Tools / Skills
```

runtime flow：

```text
Harness
  → stable instructions
  → dynamic run context
  → core Tools
  → deferred Skill/Tool catalog
  → PydanticAI Agent
  → Tool-level authorization/approval
  → canonical PydanticAI history
  → SSE/UI projection
```

当前明确延期的事项：

```text
TODO: native search_file / search primitive
```

本阶段只记录设计，不实现新的 `search_file`。
