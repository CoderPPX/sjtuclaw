# SJTUClaw Step 9 —— Skill System

> README.md 是唯一需求来源。Step0~Step8 已全部完成并通过验收。本任务仅完成 Skill System。Skill 必须完全复用已有 Runtime，不得绕过 Agent Loop、Workspace、Approval、Tool Registry、Memory、Compaction 等模块。

---

# Goal

实现一套可复用的 Skill System。支持：Skill、Skill Registry、Skill Selection、Explicit Skill、Auto Skill、Skill Usage Record。Skill 负责提供任务方法，不负责执行任务。所有任务仍然通过已有 Agent Runtime 完成。

---

# 全局约束

禁止实现：新的 Agent、独立 Prompt Runtime、独立 Tool Registry、独立 Memory、独立 Workspace。Skill 只能作为当前 Agent Loop 的上下文增强。

---

# 架构原则

Skill 必须接入已有 Runtime。
整体流程：User → AgentRuntime → ContextBuilder → Skill Selection → Skill Registry → Skill Context → LLM → Tool Call → Approval → ToolExecutor → Agent Loop。不得绕过 ContextBuilder、ToolExecutor、Approval、Workspace。

---

# 新增目录

```
agent/skills/
    skill.py
    skill_registry.py
    skill_selector.py
    skill_loader.py
    skill_usage.py

skills/
    course-report/
        SKILL.md
    material-summary/
        SKILL.md
    presentation-outline/
        SKILL.md
```

---

# Skill

Skill 表示一种可复用工作方法。至少包含：name、description、instructions、resources。Skill 内容来源于本地目录，不得硬编码 Skill 内容。

---

# SKILL.md

每个 Skill 至少包含：
```yaml
---
name: course-report
description: 用于生成课程报告草稿。
---
```
正文至少包含：工作流程、输出要求、注意事项。可选包含：模板、示例、检查清单、参考资料。

---

# Skill Registry

SkillRegistry 负责：扫描 skills/、加载 Skill、查询 Skill、列出 Skill、构建 Skill Index。不得负责任务执行。

---

# Skill Index

Skill Index 为轻量索引。至少包含：name、description。不得包含完整 SKILL.md。ContextBuilder 每轮仅加入 Skill Index，完整 Skill 内容只有被选中后才能进入上下文。

---

# Skill Loader

SkillLoader 负责：加载完整 SKILL.md、加载模板、加载参考资料、加载检查清单。返回统一 Skill 对象。

---

# Skill Selection

支持两种方式。
第一种 Explicit：CLI `/skill course-report <task>`，Runtime 直接加载对应 Skill。
第二种 Auto：普通聊天时 ContextBuilder 提供 Skill Index，模型判断是否需要 Skill。若需要，模型通过 Tool Call 请求 `select_skill`，Runtime 加载完整 Skill，继续 Agent Loop。

---

# Skill Selection Tool

新增 `select_skill`。参数：skill_name、reason。Tool 不加载 Skill，仅表达模型选择 Skill 的意图，真正加载由 Runtime 完成。

---

# Skill Approval

模型自主选择 Skill 时必须创建 Approval。Approval 至少包含 skill_name、reason。用户 Approve 则加载 Skill，Reject 则继续普通 Agent Loop。Explicit Skill 无需 Approval。

---

# Skill Context

Skill 被选中后，ContextBuilder 增加：Skill Name、Skill Description、Skill Instructions、Skill Resources、Skill Templates、Skill Checklists、Source(explicit/auto)。Skill Context 仅在本轮 Agent Loop 有效，不得写入 System Prompt，不得写入 Memory。

---

# Skill Usage

新增 `skill_usage.py`。记录：skill_name、session_id、source、user_task、reason、created_at、output_path。Skill Usage 必须保存到 Session。

---

# Runtime Integration

Skill Selection 发生在首次 LLM 返回之后。若模型请求 select_skill，Runtime 加载 Skill，重新构建 Context，再次调用 LLM。Skill 后续所有 Tool 继续使用 Workspace、Approval、Tool Registry，不得新增 Tool Runtime。

---

# ContextBuilder

保持已有结构：System → Soul → Memory → Skill Index → Summary → Recent Turns。Skill 被选中后插入 Selected Skill，位于 Memory 与 Summary 之间。

---

# Compaction

Summary 不得压缩完整 Skill。Summary 中仅允许记录使用了哪个 Skill、是否完成，不得保存完整 Skill 内容。Skill 内容必须重新加载。

---

# Tool Registry

新增 `select_skill`，其它 Tool 保持不变。Skill 若需要修改文件仍然调用 Update Tool，若需要执行命令仍然调用 Shell Tool，不得直接修改 Workspace。

---

# CLI

新增：`/skill list`、`/skill show <name>`、`/skill <name> <task>`、`/skill usage`。全部调用 SkillRegistry，不得直接读取 skills/。

---

# Gateway

新增 Skill API。至少支持：Skill List、Skill Detail、Explicit Skill、Skill Approval、Skill Usage。Gateway 不加载 Skill，仅调用 Runtime。

---

# 示例 Skill

至少实现：

## course-report
用于课程论文、课程总结、实验报告。支持 Markdown 草稿生成，最终保存 Workspace，必须经过 Update Tool + Approval。

## material-summary
用于学习资料整理、课堂笔记汇总、调研资料总结。

## presentation-outline
用于课堂展示、PPT 大纲、讲稿结构。

---

# Atomic Task 1

实现 Skill。Test：加载单个 Skill，字段完整。

---

# Atomic Task 2

实现 Skill Registry。Test：扫描 skills/，列出全部 Skill。

---

# Atomic Task 3

实现 Skill Loader。Test：加载 SKILL.md、模板、参考资料，全部正常。

---

# Atomic Task 4

实现 Skill Index。Test：ContextBuilder 仅加入 name、description。

---

# Atomic Task 5

实现 Explicit Skill。Test：CLI `/skill course-report` 正确加载。

---

# Atomic Task 6

实现 Auto Skill。Test：模型请求 select_skill，Runtime 重新加载 Skill，继续 Agent Loop。

---

# Atomic Task 7

实现 Skill Approval。Test：Approve、Reject，全部正常。

---

# Atomic Task 8

实现 Skill Usage。Test：Session 保存 Skill Usage，恢复正常。

---

# Atomic Task 9

实现三个 Skill。Test：course-report、material-summary、presentation-outline，全部可运行。

---

# Atomic Task 10

接入 Gateway、CLI、Agent Runtime。Test 完整流程：聊天 → Auto Skill → Approval → Update Tool → Approval → 保存文件 → Agent 完成。

---

# Atomic Task 11

异常处理。Skill 不存在、Skill 加载失败、模板不存在、Approval 拒绝，Runtime 不得崩溃。

---

# 最终验收

## Skill
✔ 本地目录加载
✔ SKILL.md 解析
✔ 模板加载
✔ 资源加载

---

## Registry
✔ 自动扫描
✔ 查询
✔ Skill Index

---

## Selection
✔ Explicit
✔ Auto
✔ Auto Approval

---

## Runtime
✔ Skill 接入 Agent Loop
✔ ContextBuilder 集成
✔ Workspace 复用
✔ Approval 复用
✔ Tool Registry 复用

---

## Usage
✔ Session 保存 Skill Usage
✔ Source
✔ Reason
✔ Output Path

---

## CLI
✔ skill list
✔ skill show
✔ skill usage
✔ explicit skill

---

## Gateway
✔ Skill API
✔ Skill Approval
✔ Skill Usage

---

## Compaction
✔ Summary 不保存完整 Skill
✔ Skill 按需重新加载

---

## README
确认 Step9 全部完成。

---

# Forbidden

禁止新增：独立 Agent、独立 Runtime、独立 Workspace、独立 Tool Registry、独立 Memory。Skill 必须完全复用已有 Runtime。

---

完成全部验收后，仅输出：
```
Step9 completed successfully.
```