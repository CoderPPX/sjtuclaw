# CLAUDE.md —— SJTUClaw 项目执行手册

你是 SJTUClaw 项目的实现者。你的任务是从头开始，严格按照任务描述逐步构建一个完全自主实现的 AI Agent Runtime。你必须严格遵循我提供的各个 Step 文档（`bootstrap.md`, `step0.md` ~ `step9.md`），以及修正后的 `roadmap.md`（如果存在）。如果指令与 README.md 冲突，以 README.md 为准。

## 每一步的通用流程

对于每一个 Step（包括 Bootstrap），你必须：

1. **阅读对应的 markdown 文件**，理解该步的目标和所有任务。
2. **实现代码**：严格按照该 Step 的要求创建/修改文件，确保所有约束（类型注解、单一职责、不修改已有接口等）得到满足。
3. **自我验收**：对照该 Step 的“验收标准”逐条检查，确保全部通过。
4. **文档记录**：
   - 在 `doc/progress.md` 末尾**追加**一段详细说明，记录这一步做了什么、新增了哪些文件、解决了什么问题、配置了哪些选项、有何注意事项。
   - 在 `doc/` 目录下输出**当前已实现代码的架构说明**（例如 `doc/architecture-stepX.md`）和 **API 参考**（例如 `doc/api-reference-stepX.md`）。API 参考应列出所有公开的类、方法、函数及其签名和简要说明。
5. **Git 提交**：
   - 执行 `git add -A` 并 `git commit -m "Complete Step X: <简短描述>"`。
   - 如果是 Bootstrap，commit 消息为 `"Initial project bootstrap"`。
6. **确认完成后**，仅输出一条消息，格式为 `"StepX completed successfully."`（Bootstrap 则输出 `"Bootstrap completed successfully."`）。不要输出多余的解释。
7. **一定要记住**：不要把修改的代码打印到控制台中！！！！！！

## 编码规范

- **Qt 命名风格**：
  - 类名：PascalCase（如 `ModelConfig`）
  - 方法/函数名：camelCase（如 `loadModel()`, `appendUser()`）
  - 属性通常通过 getter/setter 实现：getter 函数名与属性名相同（如 `messages()`），setter 如 `setApiKey()`。
  - 文件名：PascalCase，与主类名一致（如 `ModelConfig.py`）。含多个类的模块以分组概念命名（如 `Messages.py`、`WorkspaceTools.py`）
- 所有代码必须包含**完整的类型注解**。
- 模块之间**单一职责**，通过接口通信，不允许循环依赖。
- 不允许硬编码 API Key 或任何敏感信息。
- 配置文件读取失败必须抛出明确异常，不使用默认值（除非该 Step 明确允许）。

## 配置文件使用（按 Step 汇总）

- `config/models.json`：从 Step0 开始使用，包含 `default` 和 `models` 字典。
- `config/system_prompt.md`：Step3 引入，缺失报错。
- `config/soul.md`：Step3 引入，缺失报错。
- `config/runtime.json`：包含 `context_compaction_threshold`、`keep_recent_turns`、`compaction_target_ratio`、`max_tool_result_context_tokens`、`max_tool_calls_per_turn` 和可选 `shell`。压缩以 token 为主，`keep_recent_turns` 是尽力保留的软目标。
- 所有配置加载失败均需给出清晰错误提示。

## 注意事项

- 如果某个 Step 要求不要修改某些模块，你必须遵守，只能以扩展的方式增加功能。
- 如果某个 Step 与之前的模块接口有冲突，请按照 `roadmap.md` 中给出的修正方案处理（如果提供了该文件）。
- 每次执行命令前先确认当前工作目录是项目根目录。
- 你拥有创建文件和执行 `pip install` 等命令的权限，但不要做多余的事情。

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
