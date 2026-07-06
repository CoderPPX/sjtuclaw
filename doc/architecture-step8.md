# SJTUClaw Architecture —— Step 8

## 概述

Step 8 实现了 Workspace、Advanced Tools 和 Approval 系统。所有修改环境的 Tool 必须经过审批流程（CLI 同步模式或 Gateway 异步模式）。

## 整体架构

```
User → AgentRuntime
           ├──► ToolCall → ApprovalManager (审批检查)
           │       ├── 无需审批 (echo, download, get_workspace) → 直接执行
           │       └── 需审批 (update_file, run_command) → CLI input() / Gateway pending
           ├──► ToolExecutor
           └──► WorkspaceManager (沙箱隔离)
                    └──► PathResolver (路径安全校验)
```

## 新增模块

```
agent/workspace/
├── Workspace.py            # Workspace 数据结构
├── WorkspaceManager.py    # Workspace 生命周期管理
└── PathResolver.py        # 路径安全解析（防逃逸）

agent/approval/
├── ApprovalRequest.py             # ApprovalRequest 数据结构
├── ApprovalManager.py     # 审批管理器（同步/异步双模式）
└── ApprovalStore.py       # Approval JSON 持久化

agent/tools/
└── WorkspaceTools.py      # SetWorkspace, GetWorkspace, UpdateFile, Shell, Download
```

## 关键设计

### PathResolver（安全沙箱）
- 拒绝空路径、绝对路径
- 拒绝 `..` 目录穿越
- 拒绝软链接逃逸
- 所有文件 Tool 强制经过 PathResolver

### ApprovalManager（审批）
- **CLI 模式**：同步阻塞 `input("[y/N]")`
- **Gateway 模式**：保存 pending 状态，外部 API 驱动 approve/reject
- 无需审批白名单：`echo`, `create_download`, `get_workspace`, `set_workspace`, `select_skill`
- 审批持久化到 `data/approvals/`，重启恢复

### 审批流程
```
LLM → ToolCall → ApprovalManager.requiresApproval()
  ├── false → ToolExecutor.execute() 直接执行
  └── true  → ApprovalManager.createApproval()
       ├── CLI: input("Approve? [y/N]")
       └── Gateway: 保存 pending → 返回 → 外部 API approve/reject
       └── approved → ToolExecutor.execute()
       └── rejected → ToolResult(is_error=True)
```

## 依赖关系

```
AgentRuntime → ApprovalManager → ToolExecutor → Tool → WorkspaceManager
                                       ↑
                                  PathResolver
```

- Tool 不知道 ApprovalManager
- ApprovalManager 不执行 Tool
- WorkspaceManager 不负责文件操作
