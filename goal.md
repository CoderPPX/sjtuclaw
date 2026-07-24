# 项目目标 —— SJTUClaw

本项目从零构建一个完全自主实现的 AI Agent Runtime，名为 **SJTUClaw**。最终交付物包含：

- 支持多会话、持久化、长期记忆、上下文压缩的 Agent 核心运行时。
- 统一的消息协议和 Provider 适配层，可无缝切换 OpenAI / Anthropic。
- 工具调用系统与安全的 Workspace 沙箱，所有危险操作需经用户审批。
- HTTP Gateway 和图形化前端入口。
- 跨平台定时调度器。
- 可复用的 Skill 系统。
- config/models.json 已在 .gitignore 中忽略。首次涉及 LLM 调用的测试前，请你暂停等我填入 API Key 等信息后继续。后续测试无需重复此步骤。

开发过程采用严格分步执行：Bootstrap → Step0 → Step1 → ... → Step9。每个 Step 完成后必须提交代码并输出文档。
