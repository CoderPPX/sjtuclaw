# 配置说明

[返回 README](../README.md)

## 首次启动

从项目目录启动程序。缺失的 `config/runtime.json` 和 `config/soul.md` 会从版本化示例创建，已有文件不会被覆盖。

模型配置在 **设置 → 模型服务** 保存后写入 `config/models.json`。没有模型时可以打开界面和设置，发送消息前需要添加模型。示例中的服务商和模型名称仅演示配置结构。

其他配置按需创建。需要手动配置某项集成时，只复制对应的 `.example.json`，填写自己的信息。必需配置或集成配置存在但无效时，应修正报错文件；桌面和界面偏好配置具有默认值。

## 配置文件

| 文件 | 用途 | 设置入口或示例 |
| --- | --- | --- |
| `config/models.json` | 模型服务、模型能力和上下文预算 | 设置 → 模型服务；[示例](../config/models.example.json) |
| `config/runtime.json` | 工具调用、运行时限和默认 Shell | 设置 → 运行时；[示例](../config/runtime.example.json) |
| `config/soul.md` | 人格与回复偏好 | 设置 → 通用；[示例](../config/soul.example.md) |
| `config/permissions.json` | 审批模式、允许或拒绝规则、审批等待时间 | [示例](../config/permissions.example.json) |
| `config/shuiyuan.json` | 水源社区授权 | 设置 → 账号；[示例](../config/shuiyuan.example.json) |
| `config/sjtu.json` | 选课社区、教务系统、MOOC 凭据，以及可选门户设置 | 设置 → 账号；[示例](../config/sjtu.example.json) |
| `config/canvas.json` | Canvas 服务地址和令牌 | [示例](../config/canvas.example.json) |
| `config/search.json` | 网页搜索服务 | [示例](../config/search.example.json) |
| `config/comfyui.json` | ComfyUI 地址和工作流模板 | [示例](../config/comfyui.example.json) |
| `config/mcp.json` | Session 可连接的 MCP 工具服务 | [示例](../config/mcp.example.json) |
| `config/desktop.json` | 关闭到托盘、启动隐藏等桌面偏好 | 托盘菜单；[示例](../config/desktop.example.json) |
| `config/webgui.json` / `config/webserver.json` | 桌面、浏览器各自的界面偏好 | 设置 → 通用；[桌面示例](../config/webgui.example.json)、[浏览器示例](../config/webserver.example.json) |
| `config/workflows/shuiyuan-deepsearch.json` | 水源调研的检索、主题与并发预算 | [示例](../config/workflows/shuiyuan-deepsearch.example.json) |

模型、账号、权限和数据文件均为本地文件，不应提交到 Git。模型服务和水源账号通过设置保存后可立即使用；手动修改其他文件后，重启程序以确保生效。

## 模型与上下文

目前支持 OpenAI Chat 和 Anthropic Messages 协议。填写服务商实际提供的地址、密钥和模型名称，并设置模型是否支持工具与多模态输入。

每个模型独立配置：

| 参数 | 项目默认值 | 含义 |
| --- | --- | --- |
| 上下文长度 | `1M`，也是配置上限 | 按实际模型容量填写 |
| 压缩阈值 | `900K` | 触发历史上下文压缩的阈值 |
| 最大输出长度 | `50K` | 每次模型请求的输出预算 |

支持纯数字及 `32K`、`1M` 等写法，`K=1000`、`M=1000000`。这些默认值不是服务商能力承诺；按模型实际限制调整，并给输入内容留出空间。小上下文模型未显式设置压缩阈值时，按上下文长度的 90% 推导。

压缩只改变后续发给模型的上下文，完整历史仍保留在本地。业务工具结果的默认上限为 20,000 个 Unicode 字符，超限保留开头并标记 `truncated=true`。达到运行限制会保留进展，可继续发送消息。

## 运行时与重试

在 **设置 → 运行时** 调整最大重试次数，默认 `3`；`0` 表示不提供纠错机会。它分别用于工具调用纠错和模型无有效输出时的纠错，沿用 PydanticAI 的计数规则。额外模型请求仍受本轮请求数和运行时限约束；业务 HTTP 重试单独处理。

运行开始时固定配置快照，设置变更影响后续运行。不同 Chat／Session 可以并发；同一对话、同一 Session 工作目录仍保持执行排他。独立只读工具可在一轮中并行，写入类工具保留相应资源约束。

## 权限与命令执行

| 模式 | 默认行为 |
| --- | --- |
| 每次确认 | 读取可直接执行，修改文件或执行命令需要审批 |
| 允许编辑 | 自动批准工作区文件修改，命令执行仍需审批 |
| 只读计划 | 允许读取，拒绝修改和命令执行 |
| 完全权限 | 自动批准操作；显式拒绝规则和要求单独确认的外部写操作仍有效 |

显式允许规则可能自动批准本来需要审批的操作。“始终允许”可为当前操作添加规则；持久规则写入 `config/permissions.json`。审批等待时间不大于 0 时无限等待。

Session 的文件路径以绑定的工作区为基准，同时支持绝对路径。非完全权限模式下，文件工具要求最终路径位于工作区内；完全权限允许外部路径。当前没有 OS sandbox，Shell 进程仍可访问当前操作系统账号有权访问的资源。

每次 `run_command` 都是独立进程，`cd`、`export` 和虚拟环境激活不会跨调用保留。需要时，在同一条命令中设置环境，或直接指定虚拟环境解释器。默认命令超时 60 秒，可在单次调用中设置为 1–3600 秒；设置页的 Shell 和超时调整对新一轮运行生效。

## 附件

图片和 PDF 直接交给所选模型服务；服务不支持时会明确失败。PDF 单文件输入上限为 32 MiB，不进行本地 OCR 或 Office 文档解析。

预览使用浏览器或 Qt 的 PDF 查看器、图片显示和只读文本查看器。文本预览最多显示 200K 字符，超过 50K 字符时不做语法高亮；原始文件和模型输入不受预览长度影响。HTML、SVG 以源码或下载方式查看，不作为同源页面执行。

## 校园服务与水源调研

账号登录流程见 [README](../README.md#连接校园账号)。水源工具使用 `topic_id + post_number` 定位帖子，可直接向助手提供话题或帖子链接。当前不加载创建主题和检查回复通知工具。

`shuiyuan-deepsearch` 通过只读检索和读帖整理报告。默认最多两轮检索、五个初始查询、八个主题、三路并发；可通过对应工作流配置调整预算，代码仍保留上限。使用方式见 [Skill 说明](../skills/shuiyuan-deepsearch/SKILL.md)。

## 数据与备份

退出程序后，备份项目内的 `config/` 和 `data/`。`data/sjtuclaw.db` 保存对话历史与运行记录，其他数据包括附件、任务、记忆和日志。Qt 还会在操作系统用户数据目录保存自己的浏览器资料；恢复项目数据后，网站可能仍要求重新登录。

删除 Chat 或 Session 时，会清理相关附件、审批、Skill 记录和定时任务；取消任务只停止未来触发，保留执行历史。历史 JSON 文件由迁移模块只读导入，不会因启动迁移被删除。
