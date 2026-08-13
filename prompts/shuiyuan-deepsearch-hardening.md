# Shuiyuan DeepSearch 硬约束实施方案

## 目标

把 DeepSearch 的安全边界、预算边界和证据边界从 `SKILL.md` 的模型指令下沉到 Python 运行时。Prompt 继续负责研究策略和表达方式，但即使模型忽略 Prompt，也不能突破以下约束：

- 只能使用 Shuiyuan 只读操作；禁止发帖、回复、点赞、reaction 和其他写操作。
- 查询轮数、查询数量、主题数量、并发数、工具调用数和输入长度都有不可突破的上限。
- 进入报告的证据必须带有效 `topic_id`、绝对 URL 和可追溯的帖子标识。
- 报告必须引用已收集的证据 URL；校验失败时返回确定性的来源报告，而不是直接信任模型输出。
- Workflow 注册时就校验 capability 和预算，Gateway、`run_workflow` 工具和内部调用使用同一套规则。

## 当前风险

1. `RunWorkflowTool` 只在工具入口检查写 capability，Gateway 直接运行 Workflow 时缺少同等校验。
2. `ShuiyuanDeepSearchWorkflow` 的构造函数可以接受超出安全上限的测试或本地配置。
3. `_synthesize()` 只要求模型提供 URL，不验证 URL 是否来自证据。
4. `_evidence()` 返回普通字典，缺少强制的来源字段校验。
5. 输入问题和搜索词没有统一的长度、空值和数量校验。

## 设计

### 1. WorkflowSpec 安全元数据

为 `WorkflowSpec` 增加 `read_only` 和 `hard_limits`。`WorkflowRegistry.register()` 拒绝：

- `read_only=True` 但声明 `.write`、`.shell` 或 workspace 写能力；
- 非正数预算；
- 超过全局硬上限的并发或调用数。

这样所有入口都共享注册时的安全判断，而不是每个入口各自复制判断。

### 2. DeepSearchPolicy

新增不可被配置覆盖的硬上限：

```text
max_queries <= 5
max_topics_per_query <= 2
max_topics <= 8
max_rounds <= 2
max_workers <= 3
max_tool_calls <= 32
agents_per_round <= 5
posts_per_topic <= 8
max_read_length <= 2000
stagger_ms <= 5000
question/query 长度 <= 1000
```

配置文件只允许在硬上限内调小或调整；直接构造 Workflow 也必须经过同一策略归一化。

### 3. 只读操作边界

DeepSearch 只调用显式白名单：`search`、`readTopic`、`readPosts`、`getUser`。工作流不接收任意方法名，不把 ToolRegistry 暴露给研究阶段。`WorkflowSpec` 的 capability 校验作为第二道防线。

### 4. EvidenceRecord 与报告校验

使用结构化 `EvidenceRecord` 保存：

- `topic_id > 0`
- `url` 必须是 `http://` 或 `https://`
- `post_id > 0`、`post_number > 0`、正文和作者（缺失正文的帖子不能作为事实证据）

无效证据不进入 synthesis。报告生成后检查是否引用已收集 URL；失败时使用只由结构化证据生成的 fallback 报告。

### 5. 统一入口

`WorkflowRunner`、Gateway 和 `RunWorkflowTool` 都调用 `WorkflowRegistry` 的安全校验。Gateway 对写 Workflow 返回 403/400；工具返回错误结果，不执行 Workflow。

## 不硬编码的内容

查询角度、相关性排序、冲突观点解释、结论表达和中文风格仍交给 LLM；代码只校验可观察的结构、权限、预算和来源，不假装能够用规则判断语义正确性。

## 验证

- 注册带写 capability 的 read-only Workflow 必须失败。
- Gateway 和 `run_workflow` 都不能执行写 Workflow。
- 超预算配置被截断，超长问题/查询被拒绝。
- 缺少 topic/post/URL 的结果不能进入报告。
- LLM 返回无来源链接时自动 fallback。
- 原有全量测试和 DeepSearch 测试保持通过。
