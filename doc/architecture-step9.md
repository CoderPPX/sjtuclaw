# SJTUClaw Architecture —— Step 9

## 概述

Step 9 实现了可复用的 Skill System。Skill 是 LLM 的上下文增强，不负责执行任务（任务仍通过已有 AgentRuntime、Tool Registry、Workspace、Approval 完成）。

## 整体架构

```
User → AgentRuntime → ContextBuilder → Skill Index (轻量) → LLM
                          ↑
                Skill Selection (Explicit / Auto)
                          ↓
                SkillRegistry.get(name) → 完整 Skill 注入上下文
                          ↓
                LLM → ToolCall → Approval → Workspace → 最终输出
```

## 新增模块

```
agent/skills/
├── Skill.py                # Skill 数据结构
├── SkillLoader.py         # 从 skills/ 目录加载 SKILL.md
├── SkillRegistry.py       # 扫描、索引、加载 Skill
└── SkillUsageTracker.py          # 记录 Skill 使用情况

agent/tools/
└── SkillTools.py          # SelectSkillTool (auto selection)

skills/                     # 示例 Skill 目录
├── course-report/SKILL.md
├── material-summary/SKILL.md
└── presentation-outline/SKILL.md
```

## 关键设计

### Skill 数据结构
```python
@dataclass
class Skill:
    name: str
    description: str
    instructions: str
    resources: list[str]     # 附加文件路径
    templates: list[str]     # 模板内容
    checklists: list[str]    # 检查清单
```

### 两种选择模式

**Explicit（显式）**：
```
用户: /skill course-report 帮我写Python报告
       ↓
AgentRuntime.run(skill_name="course-report")
       ↓
ContextBuilder 注入完整 Skill 内容
       ↓
LLM 按 Skill 指令完成任务
```

**Auto（自动）**：
```
用户: 帮我写一份报告
       ↓
ContextBuilder 注入 Skill Index（仅 name + description）
       ↓
LLM 判断 → ToolCall select_skill("course-report", reason="...")
       ↓
AgentRuntime._handleSelectSkill() 加载 Skill
       ↓
下一轮 LLM 收到完整 Skill 内容 → 按流程执行
```

### Context 输出顺序

```
System Prompt → Soul → Skill Index → Memory → Selected Skill → Summary → Recent Turns
```

## 依赖关系

```
AgentRuntime → SkillRegistry → SkillLoader → skills/*.md
ContextBuilder ← SkillRegistry (注入 index + selected skill)
AgentRuntime → SkillUsageTracker (记录使用)
```

- Skill 不包含独立 Runtime
- Skill 不绕过 Tool/Approval/Workspace
- Skill Index 每轮注入，完整内容仅在选中后注入
