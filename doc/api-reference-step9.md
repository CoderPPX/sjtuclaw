# SJTUClaw API Reference —— Step 9

## agent.skills.skill

### `Skill`

```python
@dataclass
class Skill:
    name: str                       # Skill 名称
    description: str                # 简短描述
    instructions: str = ""          # 完整工作流程和指令
    resources: list[str] = []       # 附加资源文件路径
    templates: list[str] = []       # 模板内容
    checklists: list[str] = []      # 检查清单

    def toIndexEntry(self) -> dict  # 轻量索引（name + description）
    def toContextBlock(self) -> str # 完整上下文块（Markdown格式）
```

## agent.skills.skill_loader

### `SkillLoader`

从 `skills/<name>/SKILL.md` 加载 Skill。

```python
class SkillLoader:
    def load(self, skill_name: str) -> Skill      # 抛 SkillLoadError 若不存在
```

**SKILL.md 格式**：
```yaml
---
name: skill-name
description: 简短描述
---
# 工作流程
...
# 输出要求
...
# 注意事项
...
```

## agent.skills.skill_registry

### `SkillRegistry`

```python
class SkillRegistry:
    def __init__(self, skill_loader: SkillLoader | None = None) -> None
    def get(self, name: str) -> Skill | None       # 加载完整 Skill
    def listAll(self) -> list[Skill]                # 列出所有 Skill
    def index(self) -> list[dict]                   # 轻量索引 [{"name": ..., "description": ...}]
```

## agent.skills.skill_usage

### `SkillUsageTracker`

```python
class SkillUsageTracker:
    def record(self, record: SkillUsageRecord) -> None
    def listForSession(self, session_id: str) -> list[dict]
```

### `SkillUsageRecord`

```python
class SkillUsageRecord:
    def __init__(
        self,
        skill_name: str,
        session_id: str,
        source: str,        # "explicit" 或 "auto"
        user_task: str,     # 用户任务描述
        reason: str = "",   # 选择原因
        output_path: str = "",  # 输出文件路径
    ) -> None
```

## agent.tools.skill_tools

### `SelectSkillTool`

Tool name: `select_skill`

LLM 通过此 Tool 请求加载 Skill。Tool 不真正加载 Skill，仅表达 LLM 的意图。
Runtime 在 `_handleSelectSkill()` 中完成加载和 Usage 记录。

- Parameters: `skill_name` (str), `reason` (str)
- 无需 Approval（在 approved_direct 列表中）

## agent.runtime.agent_runtime（更新）

```python
class AgentRuntime:
    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str
    def setSkillRegistry(self, registry) -> None
    # 内部：_handleSelectSkill() 处理 auto skill selection
```

## agent.runtime.chat_service（更新）

```python
class ChatService:
    def send(self, user_text: str) -> str
    def sendWithSkill(self, user_text: str, skill_name: str) -> str  # 新增
```

## ContextBuilder（更新）

```python
class ContextBuilder:
    def setSkillRegistry(self, registry) -> None
    def setSelectedSkill(self, skill_name: str | None) -> None
    selectedSkill: str | None   # 当前选中的 Skill
```

输出顺序：System Prompt → Soul → Skill Index → Memory → Selected Skill → Summary → Recent Turns

## CLI 命令

| 命令 | 说明 |
|------|------|
| `/skill list` | 列出所有可用 Skill |
| `/skill show <name>` | 显示 Skill 完整内容 |
| `/skill <name> <task>` | 使用指定 Skill 执行任务 |
| `/skill usage` | 查看当前 Session 的 Skill 使用记录 |

## 当前 Skill

| Skill | 目录 | 用途 |
|-------|------|------|
| shuiyuan-deepsearch | skills/shuiyuan-deepsearch/ | 水源社区多来源只读深度调研 |

Shuiyuan 普通阅读和文化语境解释不再通过 Skill 提供：

- 普通阅读使用 Shuiyuan Tools；
- 文化解释使用 `read_shuiyuan_culture` 只读 Tool；
- `skills/shuiyuan/references/culture-guide.md` 作为本地按需读取的指南资源保留。
