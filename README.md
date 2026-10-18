# SJTUClaw

SJTUClaw 是一个本地运行的中文 AI Agent。它把多轮会话、长期记忆、上下文压缩、工具调用、工作区权限、附件、定时任务和 Skills 组织在 PydanticAI backend 中，面向 PC 浏览器与 Qt WebGUI 提供统一 Web Gateway。CLI 已移除；pet 和 feishu 源码保留，但不检查或适配新版接口兼容性。

## 功能概览

- Session：绑定一个工作区，可读写文件、运行 shell，并通过 approval 控制高风险操作。
- Chat：不绑定工作区，支持对话、附件、允许的校园/搜索/生图能力和定时任务；外部写操作仍受审批策略约束。
- Memory：跨 Session 的长期记忆，支持 `/memory add/list/delete`。
- Compaction：Session/Chat 按完整 turn 和实际 token 预算自动压缩，也可使用 `/compact` 手动压缩；完整历史仍保留在本地。
- Scheduler：支持 cron 周期任务和 ISO-8601 一次性任务，任务结果写回所属 Session 或 Chat。
- GUI 周任务使用 `mon`–`sun` 名称，工作日为 `mon-fri`。高级 cron 与旧数字表达式沿用 APScheduler 语义（周一=0），实际下次时间由后端计算；已有任务不会自动平移星期。
- Skills：扫描 `skills/`，支持显式 `/skill <name> <task>` 和模型自主选择；`shuiyuan-deepsearch` 提供水源社区多来源只读调研流程。
- Workflows：在普通 Agent loop 之外提供有预算、阶段、并发和 abort 边界的长任务；当前 `shuiyuan_deepsearch` 通过通用 `run_workflow` 工具暴露。
- Gateway/Web：提供 Session、Chat、附件、审批、任务和 Skill 管理接口及网页界面。
- Shuiyuan：可选的 SJTU 水源论坛搜索、阅读、回复、点赞、reaction 和回复监听。

## 环境要求

- Python 3.10+
- Node.js 24+（仅在修改 Web UI、重新打包前端时需要）
- Git

## 快速部署

以下步骤将依赖安装到当前 Python 的全局环境；本项目不创建或使用 virtualenv/venv。

```bash
git clone <repo-url> sjtuclaw
cd sjtuclaw
python3 -m pip install --break-system-packages -r requirements.txt
```

复制并填写运行所需配置（至少包括模型、运行时和人格设定）：

```bash
cp config/models.example.json config/models.json
cp config/runtime.example.json config/runtime.json
cp config/soul.example.md config/soul.md
```

编辑 `config/models.json`，填入 provider 的 `base_url`、`api_key` 和模型名称。配置文件只保存在本机，不要提交到 Git。

启动 Web UI（适合常驻部署）：

```bash
python -m app.webserver --host 127.0.0.1 --port 8000
```

然后访问 <http://127.0.0.1:8000>。Qt 桌面入口使用 `python -m app.webgui`；Session 通过侧栏创建并选择真实工作区。修改 Web UI 源码后再执行 `npm install` 和 `./scripts/build-webgui.sh`。

## 配置

快速部署步骤已经创建了运行所需的本地配置文件；它们均被 `.gitignore` 忽略。

然后编辑 `config/models.json`，填写 provider、base_url、api_key、model 和 max_tokens。不要把真实配置提交到 Git。

其他配置：

- `config/permissions.json`：审批模式、规则和超时。
- `config/soul.md`：由示例复制的本地人格设定，启动 Runtime 时必需。系统提示词不是配置项，它随代码放在 `agent/context/system_prompt.md`。
- `config/shuiyuan.json`：水源 API 配置。
- `config/feishu.json`：保留的飞书源码配置，不属于当前兼容性验收范围。
- `config/workflows/shuiyuan-deepsearch.json`：DeepSearch 的查询、主题、并发和总调用上限；即使被调大，代码仍保留安全上限。

## 启动

Backend 使用单进程 FastAPI + asyncio Agent runs；不要使用多个 Uvicorn worker。不同 Session/Chat 可以并发，同一 owner 串行，同一 Workspace 的 Session run 串行。

Qt WebGUI：

```bash
python -m app.webgui
```

WebServer（默认监听 `127.0.0.1:8000`）：

```bash
python -m app.webserver
```

浏览器打开 <http://127.0.0.1:8000>。Gateway 会统一调用已有 Session/Chat Runtime，不会在前端单独调用 LLM。

远程个人访问使用 SSH 转发，例如 `ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 user@server`，然后打开本机 `http://127.0.0.1:18000`。页面与 API 保持同源，不需要开放 CORS。

Gateway 检查 Host 并拒绝跨来源的浏览器 API 请求；默认接受 localhost、127.0.0.1 和 ::1。反向代理部署使用 `SJTUCLAW_ALLOWED_HOSTS=agent.example.com` 显式添加域名（逗号分隔，不含协议、端口或通配符），保留请求 Host 并正确传递 HTTPS scheme。该选项不是认证；公网访问必须由入口代理提供 HTTPS 与访问认证，后端端口保持不可从公网直接访问。Qt 的 icourse 登录窗口、Cookie 捕获及 Python 客户端请求不受这些入站检查影响。

附件 URL 只服务已存在的 Chat/Session。新文件以随机 ID 存储，原始文件名只作元数据；旧附件无需迁移。仅 PDF 和验证后的 PNG/JPEG/GIF/WebP 支持内联显示，HTML/SVG 等通过源码预览或下载查看。

`app/pet`、`app/feishu` 为保留的旧入口源码，不属于当前运行兼容性与测试范围。

水源认证可以在 Settings → Authentication 中完成：点击 Sign in，打开授权页面，授权后粘贴加密响应并保存。验证成功后，工具和 DeepSearch 工作流立即更新，无需重启。桌面版和 PC 浏览器均支持该流程。

也可以使用独立授权窗口：

```bash
python -m app.shuiyuan
```

## 数据目录

运行数据默认位于 `data/`，包括 `sjtuclaw.db`（原生 Session/Chat history、run、interaction）、attachments、tasks、memory 和日志。它们均不应提交到 Git。旧的 `data/sessions/*.json` 与 `data/chats/*.json` 会作为只读来源迁移，不会被启动迁移删除。删除 Session 会清理其附件、审批、Skill 记录和关联定时任务；删除 Chat 会清理其附件、审批和关联定时任务；取消任务则保留任务和执行历史，仅停止未来触发。

## Web UI 使用

Web 界面支持：

1. 创建、切换、重命名和删除 Session/Chat。
2. 上传附件并按 owner 隔离 metadata。
3. 查看和处理 approval。
4. 创建 cron/一次性任务，查看状态、下一次触发时间和运行历史，取消未来触发。
5. 查看当前仓库实际扫描到的 Skills，并在 Session 中选择 Skill。

Chat 模式不提供工作区文件读写、shell 或 Session Skill；定时任务使用同一 runner，并关闭交互等待。Session 模式才提供完整工作区工具。

### DeepSearch

选择 `shuiyuan-deepsearch` Skill 后，模型会优先调用：

```json
{
  "workflow_id": "shuiyuan_deepsearch",
  "input": {"question": "你要研究的水源问题"}
}
```

工作流只使用已有 Shuiyuan 只读客户端，最多 2 轮检索、5 个初始查询、8 个主题和 3 路并发；搜索与读取会在工作流内部并发，普通同一轮 LLM 工具调用仍按顺序执行。报告中的证据包含主题 ID、帖子信息和真实 URL，失败或材料不足会显式返回。

### 架构演进

详细设计、迁移边界和未来 Integration 接入协议见 [`prompts/architecture.md`](prompts/architecture.md)。PydanticAI backend 的完整迁移执行规范见 [`prompts/pydantic-backend.md`](prompts/pydantic-backend.md)。核心边界是：PydanticAI 管理 Agent loop/provider/tool calling/stream/cancellation，Integration 管理外部 API，Tool 声明 capability，Skill 描述方法和依赖，Workflow 管理多阶段任务，PC WebGUI/Gateway 只消费统一 Runtime 结果。

DeepSearch 的代码硬约束和验证规则见 [`prompts/shuiyuan-deepsearch-hardening.md`](prompts/shuiyuan-deepsearch-hardening.md)。

## 开发和测试

运行支持范围内的完整测试（需要 pytest；测试在临时目录中隔离用户数据，只复制版本化示例和 Skill 资源）：

```bash
python -m pip install --break-system-packages -r requirements-dev.txt
python scripts/test-backend.py -q
python -m compileall -q agent app/runtime app/webgui app/webserver gateway tests
```

GUI 行为回归使用临时浏览器 profile 和模拟接口，不连接真实账号：

```bash
npm run test:webgui
npm run test:webgui:flows
```

浏览器测试默认使用本机 Chrome（可通过 `SJTUCLAW_TEST_BROWSER` 指定路径），其余环境使用 Playwright 的 Chromium。

旧版 GUI 创建的 glob 规则和数字星期任务缺少来源标记，可运行只读检查：

```bash
python scripts/audit_legacy_settings.py
```

输出仅包含待核对项的位置，不输出命令正文、任务提示词或凭据，也不修改配置。含 glob 字符的规则不一定有误：确认原意后在现有 permissions 配置中重建精确规则；确认日期有误的旧任务通过创建正确任务、取消旧任务修正，历史保留。

修改 Web UI 后重新构建：

```bash
./scripts/build-webgui.sh
```

提交前建议执行：

```bash
git diff --check
git status --short
```

## 项目结构

```text
agent/       Runtime、Session/Chat、Context、Memory、Tools、Skills、Scheduler
app/         WebServer、PC WebGUI、保留的 pet/feishu、辅助授权入口
gateway/     HTTP API、附件、审批、任务和 Skill 路由
config/      示例配置和本地运行配置
skills/      可扫描的 SKILL.md 扩展
tests/       Python unittest 测试
```

## 贡献流程

1. 从最新分支创建功能分支：`git switch -c feat/<name>`。
2. 修改代码和对应测试；保持 Runtime、Gateway 和各入口复用同一套底层逻辑。
3. 运行完整测试、编译检查和 `git diff --check`。
4. 提交清晰的 commit，说明行为变化和验证结果。
5. 推送分支并创建 Pull Request，描述兼容性、配置变化和已知限制。

不要提交 API Key、`config/*.json` 实例、`data/`、日志、构建缓存或个人工作区文件。

## 相关文档

- [Skill 目录](skills/)
- [水源交接说明](prompts/shuiyuan/)

## 当前核心架构

生产只保留 `PydanticConversationRunner`；会话服务直接使用 SQLite repository，无 JSON 写入 fallback 或全局 current owner。模型原生 history 直接存储，UI 投影仅用于展示。权限规则由 `PermissionRules` 管理，审批/提问通过 `InteractionBroker` 与 repository 记录。旧 JSON 与 schema v1 数据由独立的只读导入/升级逻辑迁移，原数据文件保留。

详见 [当前架构](doc/architecture-current.md)。历史 Step 文档与旧 API 参考属于演进记录，不代表当前内部接口。WebGUI 验证范围为 PC 浏览器，不要求移动端兼容。

### 模型上下文、工具结果与命令

每个模型可配置 `context_size`（默认/上限 `1M`）和 `compaction_threshold`（默认 `900K`）。K/M 为十进制；小窗口未设阈值时按 90% 推导，模型实际部署容量应匹配配置。每次模型请求前检查预算，压缩不删除原始历史；工具循环也可压缩已完成的安全工具组。

业务工具结果统一为 `{truncated, content}`，最多 20,000 Unicode 字符，超限省略尾部并保留合法 JSON。达到任务请求/工具限制会保存进展，用户可发送“继续”。辅助摘要用量单独记录，未合并到主任务 token 硬上限。

Session 命令使用 `run_command(command, workdir=".", timeout=None)`，无需 new_shell。每次执行独立，cd/export/venv 激活不跨调用保留；可用显式 venv 解释器或同一命令内激活。默认超时 60 秒，可覆盖为 1..3600 秒。Settings 中 Shell/超时修改对新 run 生效。

相对路径基于绑定 workspace，绝对路径可用；非 Full 要求最终路径在 workspace 内，Full 允许外部路径。当前未启用 OS sandbox，Shell 进程仍可访问 OS 允许的资源。保留旧 data/shells 文件但不恢复其状态。平台验证范围见 [当前架构](doc/architecture-current.md)。

水源工具统一以 `topic_id + post_number` 定位，正文名 `content`；回复整个话题默认楼号 1。批量读取使用 `post_numbers`，点赞/表情重复调用确保添加。创建话题和检查回复通知暂不加载。

### Attachments

Images and PDF files are sent directly to the selected model. PDF support is
determined by the provider response; unsupported inputs fail explicitly without
dropping the document. PDF inputs are limited to 32 MiB per file. Office files
are stored and downloadable but are not parsed by the application.

Preview uses native browser/Qt WebEngine PDF viewing, image display, and a
read-only source viewer. Text previews show at most 200K characters; syntax
highlighting is selected by extension and disabled above 50K characters.
Preview limits do not change the original attachment or model input.

Session file tools follow a compact read/write/edit/shell interface: read_file
accepts a 1-based offset and optional line limit; write_file creates or completely
overwrites; edit_file applies unique, non-overlapping replacements in an edits
array against the original file. Directory listing and search use run_command.
