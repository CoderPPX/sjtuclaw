# SJTUClaw Architecture —— Bootstrap

## 概述

Bootstrap 阶段仅完成项目基础设施搭建，尚未实现任何业务代码。整体架构遵循 README.md 中定义的模块划分。

## 目录结构

```
sjtuclaw/
├── agent/                    # Agent 核心运行时
│   ├── runtime/              # Runtime、Agent Loop、Conversation、ChatService
│   ├── providers/            # LLM Provider 适配层（ModelConfig, LLMClient, Adapter）
│   ├── context/              # 上下文构建（ContextBuilder, Summary, Compaction）
│   ├── sessions/             # Session 管理（Session, SessionStore, SessionManager）
│   ├── memory/               # 长期记忆（Memory, MemoryStore）
│   ├── tools/                # 工具系统（Tool, ToolRegistry, ToolExecutor）
│   ├── scheduler/            # 定时调度器（Scheduler, SchedulerManager, Task）
│   ├── workspace/            # 工作区沙箱（Workspace, WorkspaceManager, PathResolver）
│   ├── approval/             # 审批系统（Approval, ApprovalManager, ApprovalStore）
│   └── skills/               # 技能系统（Skill, SkillRegistry, SkillLoader）
├── gateway/                  # HTTP Gateway（FastAPI）
├── cli/                      # 命令行界面
├── desktop/                  # 桌面应用
├── app/webgui/                 # 前端资源
├── tests/                    # 测试
├── scripts/                  # 脚本
├── config/                   # 配置文件（模板）
├── data/                     # 运行时数据
│   ├── attachments/
│   ├── downloads/
│   └── workspace/
├── logs/                     # 日志
└── docs/                     # 文档
```

## 设计原则

- **单一职责**：每个模块只负责一件事情，通过接口通信
- **无循环依赖**：依赖方向严格自上而下
- **Qt 命名风格**：类名 PascalCase，方法 camelCase，文件名 snake_case
- **完整类型注解**：所有代码必须包含类型注解
- **不硬编码敏感信息**：API Key 等通过配置文件加载

## 配置管理

- `config/models.json`：LLM 模型配置（type, base_url, api_key, model）
- `config/system_prompt.md`：系统提示词（Step3 引入）
- `config/soul.md`：Agent 人格定义（Step3 引入）
- `config/runtime.json`：运行时配置（Step4 引入）
- 所有配置文件缺失时抛出明确异常，不使用默认值

## 依赖方向（规划）

```
CLI / GUI / Gateway → AgentRuntime → SessionManager → ContextBuilder → LLMClient
```
