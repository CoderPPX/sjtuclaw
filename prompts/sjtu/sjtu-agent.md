# sjtuclaw 拓展建议（基于 sjtu-agent 项目阅读）

> 来源：通读 `.pytest_cache/sjtu-agent/`（独立项目 `sjtu-agent`，SJTU 校园助手 CLI）。
> 结论：sjtu-agent 的**业务能力**远超 sjtuclaw，但 **agent runtime/skill/scheduler 架构**反而是 sjtuclaw 更强、更模块化。所以拓展方向 = 把 sjtu-agent 的*能力*移植到 sjtuclaw 的*扩展点*（`Tool` ABC / `Skill` 目录 / `SchedulerManager.createTask` / `ContextBuilder` / config loader 模式），几乎不动核心。
>
> **更新（2026-07-28）**：第 1、2 项（MCP 客户端、Canvas 工具集）已落地，分别见 `agent/integrations/mcp/` 与 `agent/integrations/canvas/`；下文相关条目标 ✅。其余建议仍未实现。

## sjtu-agent 是什么

面向上海交大学生的可部署 LLM 校园助手 CLI（v0.7.1）。把分散在 4 个教学平台 + 邮箱 + 论坛 + 教务处的校园信息聚合到一个 CLI + 多平台 Bot + MCP server 后面，用交大"致远一号"LLM 驱动。跨平台，按 `sys.platform` 分发到 launchd/systemd/Task Scheduler/psmux 守护进程。

### 与 sjtuclaw 的重叠

| 能力 | sjtu-agent | sjtuclaw | 重叠情况 |
|---|---|---|---|
| Agent runtime | 自研单 loop | `AgentRuntime` Session+Chat 双域 + Tool/Skill/Scheduler 分层 | sjtuclaw 更模块化 |
| 水源社区 | 仅生成 User-Api-Key | `agent/integrations/shuiyuan/` 完整 Discourse 客户端 + 9 个 Tool | **sjtuclaw 更完整，直接复用** |
| 飞书 | 仅出站 send_text/post | `app/feishu/FeishuBot` 长连接入站+出站+卡片流式 | **sjtuclaw 更完整** |
| Skills | prompt-only `SKILL.md` 注入 | Anthropic 风格 Skill（frontmatter + scripts/references/assets + 可调用） | **sjtuclaw 更强** |
| 调度 | OS 级守护进程 | APScheduler 进程内 cron + 一次性 | 互补 |
| MCP | 客户端（stdio/sse/http）+ 服务端（FastMCP） | ✅ 客户端已实现（`agent/integrations/mcp/`：`MCPClient` 同步桥接 + 短生命周期 session，stdio/sse/streamable_http；`MCPToolAdapter` 包成 `Tool`，`safety=shell` 默认门控）；服务端（FastMCP）未做 | 客户端已移植 |
| Canvas/Overleaf/邮箱/日历/MATLAB | 有 | ✅ Canvas 已实现（`agent/integrations/canvas/`，8 个 `Tool`，Bearer token 绕开 jAccount）；Overleaf/邮箱/日历/MATLAB 仍无 | Canvas 已移植，余仍空白 |
| 跨会话语义记忆 | ChromaDB | 仅会话内 compaction | sjtu-agent 填补空白 |

## 最高杠杆的 3 项（建议优先；MCP/Canvas ✅ 已落地，跨会话记忆仍空白）

### 1. MCP 客户端 ★★★★★ ✅ 已落地
**已实现**（`agent/integrations/mcp/`：`MCPClient` 同步桥接 + 短生命周期 session，`MCPToolAdapter` 包成 `Tool`，`safety=shell` 默认门控，`config/mcp.json` 条件注册，工具命名 `mcp__{server}__{tool}`；原 `mcp/` Skill 根已删除，shuiyuan-mcp 改名 `skills/shuiyuan`）。这是最大的能力乘数--接一次，filesystem/git/browser/任意第三方 MCP server 的工具全可用。
- **落地**：新增 `agent/integrations/mcp/MCPClient.py`（移植 sjtu-agent `extensions/mcp_client.py` 的同步桥接 + 短生命周期 session），`agent/integrations/mcp/MCPToolAdapter.py` 把每个 MCP 工具包成 `Tool` 子类（`safety_level=shell`，外部命令不可信），在 `app/runtime/__init__.py` 启动时读 `config/mcp.json` 注册。工具命名 `mcp__{server}__{tool}`。
- **难点**：async->sync 桥接（sjtuclaw 是同步 `_runLoop`）；安全门控直接复用 sjtuclaw 已有的 `ApprovalManager`，比 sjtu-agent 的两步确认更顺。
- ⚠️ 命名冲突：MCP 客户端代码放 `agent/integrations/mcp/`，配置 `config/mcp.json`，与 Skill 根 `mcp/` 分开（或把 Skill 根改名）。

### 2. Canvas LMS 工具集 ★★★★★ ✅ 已落地
学术场景核心；Canvas REST + Bearer token 干净稳定（`oc.sjtu.edu.cn`），且 sjtuclaw 已有 `skills/course-report`、`skills/material-summary` 缺数据源。
- **落地**：**完全镜像 `agent/integrations/shuiyuan/` 结构**--`agent/integrations/canvas/{CanvasConfig,CanvasClient,CanvasTools}.py`，8-10 个 `Tool`（list_courses/assignments/announcements/quizzes/todo/files/download），全部 `read_only`、下载 `write`。条件注册照 Shuiyuan 模式（`if canvas_config.hasToken`）。
- **难点**：token 用户手填即可（**绕开 jAccount**）；下载文件落到 session workspace 并注册为 attachment；保留 SJTU Canvas `include[]=submission` bug 的绕法。

### 3. 跨会话语义记忆（ChromaDB）★★★★☆
sjtuclaw 现在只有会话内 `CompactionManager` 压缩，无跨会话召回。这是 agent 从"一次性"变"持续助手"的门槛。
- **落地**：新增 `agent/memory/MemoryStore.py`（移植 `memory.py`：ChromaDB `PersistentClient` at `data/chroma_memory`，`store/search/build_memory_context`，**严格 `where user_id` 过滤，失败返空不泄露**）。在 `ContextBuilder.build` 拼 system prompt 时检索 top-N 注入 `## 相关历史记忆`；会话结束/compaction 时复用 sjtuclaw 已有的 `Summarizer` 再提炼"可记忆事实"存入。
- **难点**：ChromaDB 重依赖 + 首启下载 embedding 模型（中文建议换 `bge-small-zh`）；user 隔离（sjtuclaw 当前单用户，多用户时 `where` 必须严）。

## 第二梯队（让 Scheduler 真正能主动干活）

| 拓展 | 怎么落地 | 价值 | 难度 |
|---|---|---|---|
| **通知分发器 + NotifyTool** | 移植 `notifications.py` 的 `send_notification`；飞书渠道**直接复用 sjtuclaw `FeishuSender`**，系统通知用 plyer；加 `NotifyTool`（`write`，仅 Session 域） | 定时任务结果能推到飞书/桌面，从被动问答变主动助手 | 中 |
| **邮件监控 Tool + 定时任务** | `imaplib` 只读（`BODY.PEEK[]` 永不发送/删除），配 `SchedulerManager.createTask("*/30 * * * *", "检查新邮件摘要重要的发我")`--agent 自动调 ListEmails+Notify，**无需新调度代码** | 演示 Scheduler+Tool+Notify 闭环；零依赖（标准库） | 低-中 |
| **SJTU LaTeX 论文 Skill** | 用 sjtuclaw 已有的可执行 Skill 机制，做 `skills/sjtu-thesis/`：内置模板 + `scripts/{clone,compile,push}.py`（移植 `overleaf_client.py` 的 git/xelatex 调用），agent 经 `run_skill_script` 调用 | **纯 Skill，零核心改动**；展示 sjtuclaw Skill 比 sjtu-agent prompt-only 强 | 中 |
| **学术日历注入** | 拷 `academic_calendar.json` 到 `config/`，`ContextBuilder.build` 加一句今日校历上下文 | 调休/放假影响课表/DDL 准确性；零依赖零风险 | 低 |
| **作业解题 Skill** | 依赖上面 Canvas+LaTeX 就位后，Skill 指导 agent 自主 `list_assignments->download->分析->写 _解答.tex->compile`；MATLAB 画图可作 `RunMatlabTool` | 高价值学术场景；比 sjtu-agent 硬编码 pipeline 更灵活 | 中-高 |

> 备选：Telegram Bot 入口（镜像 `app/feishu/`）、新闻聚合定时任务（复用 sjtuclaw 已有 `SearchShuiyuanTool` + 加 jwc RSS Tool）、OS 级守护进程安装器（launchd/systemd 开机自启，但 sjtuclaw 是交互式 runtime，优先级低）。

## ⚠️ 避免移植的部分

1. **jAccount SSO 自动化**（`login.py` Playwright + 三级验证码回退）--脆弱、灰色，只服务于 phycai/aihaoke/icourse 这类**无 API 只能爬**的门户。sjtuclaw 只接 Canvas（Bearer token）和水源（User-Api-Key 官方协议）即可完全绕开。
2. **phycai/aihaoke/icourse 爬虫 + 验证码绕过**--合规风险，不建议。
3. **重写水源/飞书**--sjtuclaw 的 `agent/integrations/shuiyuan/`（9 个 Tool）和 `app/feishu/FeishuSender` 已比 sjtu-agent 完整，通知分发器的飞书渠道直接调 `FeishuSender`，别引入 sjtu-agent 的 `feishu_client`。
4. **OS 级调度守护进程**--除非有常驻需求；sjtuclaw 的 `SchedulerManager.createTask(跑 prompt)` 比 sjtu-agent 的"跑子命令脚本"更灵活，日报告/提醒应表达为"定时跑一个 prompt 让 agent 调 Tool"，而非移植脚本。
5. **配置纪律**：sjtu-agent 的 `ConfigStore` 宽容（缺失返空），与 sjtuclaw "配置缺失必须抛错"相反--移植时按 sjtuclaw 规范：必需配置抛错，可选配置返默认。

## 风险与注意事项

- **jAccount 是脆弱依赖**：仅服务于无 API、只能爬的 SJTU 门户；`proposal-official-support.md` 也承认其不稳定，正请求学校给 OAuth。sjtuclaw 接 Canvas（Bearer token）+ 水源（User-Api-Key 官方协议）可绕开。
- **API 合规**：Canvas Bearer token（用户作用域，合规）；水源 Discourse User-Api-Key（官方协议，合规，sjtuclaw `ApiKeyFlow.py` 已实现等价流程）；Overleaf Git Bridge（官方功能，但 `git push` 是写操作需 `write`+审批）；phycai/aihaoke/icourse 爬虫+验证码绕过属灰色，不建议；食堂 `campuslife.sjtu.edu.cn` 公开无认证，合规。
- **平台依赖**：launchd（macOS）/taskschd（Windows）/systemd（Linux）按 `sys.platform` 分发，sjtuclaw 跨平台，移植守护进程必须三平台都支持或明确降级。
- **安全**：`atomic_write_json` 防半写文件触发"重发所有提醒"（sjtuclaw 已有 `atomicWriteJson`）；外部 MCP 命令应映射到 `ApprovalManager` 的 `safety=shell` 门控；`RunCommandTool` 执行子进程时是否剥离 `JACCOUNT_PASSWORD`/`ZHIYUAN_API_KEY` 等敏感 env 需 audit（sjtuclaw `LLMClient` 已剥离 `ANTHROPIC_*`/`OPENAI_*`，但 shell 工具未必）。
- **`mcp/` 目录语义冲突**（已解决）：原 `mcp/` Skill 根已删除（shuiyuan-mcp 改名 `skills/shuiyuan`），MCP 客户端代码在 `agent/integrations/mcp/`、配置 `config/mcp.json`，不再混淆。

## 总结

最该做的是三块--**(1) MCP 客户端** ✅ 已落地（`agent/integrations/mcp/`，最大生态杠杆）、**(2) Canvas 工具集** ✅ 已落地（`agent/integrations/canvas/`，学术场景，镜像 Shuiyuan 模式；作业/LaTeX Skill 仍未做）、**(3) 跨会话语义记忆 + 通知分发器 + 邮件 Tool**（让 Scheduler 真正能主动工作，仍未做）。三者都映射到 sjtuclaw 现有扩展点（`Tool` ABC、`Skill` 目录、`SchedulerManager.createTask`、`ContextBuilder`、config loader 模式），无需改核心接口。应避免移植 jAccount 自动化、phycai/aihaoke 爬虫、OS 级守护进程这些脆弱或平台耦合的部分。
