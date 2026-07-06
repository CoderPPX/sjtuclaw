# SJTUClaw Step 7 —— Cross-Platform Scheduler

> README.md 是唯一需求来源。Step0~Step6 已全部完成并通过验收。本任务仅完成 Scheduler。Scheduler 必须提供跨平台抽象接口，但当前仅实现 Unix（cron/systemd）后端。**不要实现 Workspace、Approval、Skill 等 Step8+ 内容。**

---

# Goal

实现一个跨平台 Scheduler 框架。Scheduler 负责：创建定时任务、更新定时任务、删除定时任务、启用/禁用任务、查询任务、触发任务。Scheduler 不负责 LLM、Context、Tool、Gateway、Session 管理。Scheduler 触发任务后，必须调用已有 AgentRuntime。

---

# 全局约束

禁止实现：Workspace、Approval、Skill、云调度服务、Windows Scheduler、macOS LaunchAgent。当前仅实现 Cron、systemd timer（可选）。所有平台相关代码必须隔离。

---

# 架构原则

所有业务逻辑必须依赖 Scheduler 抽象接口。不得直接调用 crontab、systemctl。
正确架构：AgentRuntime ↑ SchedulerManager ↑ Scheduler ↑ CronScheduler
以后新增 WindowsTaskScheduler、LaunchdScheduler 无需修改上层代码。

---

# 新增目录

```
agent/scheduler/
    scheduler.py
    scheduler_manager.py
    task.py
    cron_scheduler.py
```

---

# Scheduler Interface

新增：`scheduler.py`
定义抽象接口：`start()`、`stop()`、`create_task()`、`update_task()`、`delete_task()`、`enable_task()`、`disable_task()`、`trigger_task()`、`list_tasks()`。所有平台实现必须继承该接口，不得暴露平台实现细节。

---

# Task

新增：`task.py`
定义统一 Task。至少包含：`task_id`、`session_id`、`name`、`prompt`、`cron_expression`、`enabled`、`created_at`、`updated_at`。Task 必须平台无关，不得保存 cron 文件路径、systemd unit 文件路径。

---

# SchedulerManager

新增：`scheduler_manager.py`
负责：加载 Scheduler、创建 Task、更新 Task、删除 Task、查询 Task、调用 Scheduler。SchedulerManager 是 Runtime 唯一访问 Scheduler 的入口。

---

# Unix Scheduler

新增：`cron_scheduler.py`
当前实现 Linux Cron，可选实现 systemd timer。不得影响 Scheduler 接口。所有平台命令必须封装在 CronScheduler 内。

---

# Runtime Integration

Scheduler 触发任务流程：Scheduler → SchedulerManager → SessionManager → AgentRuntime.run() → Conversation → Memory → Summary → Tool Loop。不得直接调用 LLMClient，不得绕过 AgentRuntime。

---

# Session

Task 必须绑定 Session。触发任务时恢复对应 Session，继续已有上下文。不得创建临时 Session。

---

# Trigger

Scheduler 触发等价于用户发送 prompt。AgentRuntime 不需要区分用户输入还是 Scheduler 输入。

---

# Persistence

Task 必须持久化。新增：`scheduler_store.py`
保存 Task、Cron Expression、Enabled。程序重启自动恢复。不得依赖 crontab 作为唯一数据源。

---

# CLI

新增：`/schedule create`、`/schedule update`、`/schedule delete`、`/schedule enable`、`/schedule disable`、`/schedule list`、`/schedule trigger`。CLI 全部调用 SchedulerManager，不得直接调用 CronScheduler。

---

# Atomic Task 1

实现 Scheduler Interface。Test：创建 MockScheduler，所有接口可调用。

---

# Atomic Task 2

实现 Task。Test：创建 Task，字段完整，序列化正常。

---

# Atomic Task 3

实现 SchedulerManager。Test：创建、更新、删除、查询，全部正常。

---

# Atomic Task 4

实现 SchedulerStore。Test：保存 Task，程序重启，恢复成功。

---

# Atomic Task 5

实现 CronScheduler。Test：创建 Cron Job、删除 Cron Job、更新 Cron Job，全部正常。

---

# Atomic Task 6

接入 AgentRuntime。Test：Scheduler 触发，成功恢复 Session，调用 AgentRuntime.run()。

---

# Atomic Task 7

实现 CLI。Test：创建任务、查看任务、删除任务，全部正常。

---

# Atomic Task 8

异常处理。非法 Cron：创建失败。Session 不存在：触发失败。Cron 执行失败：记录日志。程序不得崩溃。

---

# Atomic Task 9

代码整理。
最终依赖：CLI → SchedulerManager → Scheduler → CronScheduler。SchedulerManager → AgentRuntime。Runtime 不依赖 CronScheduler。

---

# 最终验收

## Scheduler
✔ 提供统一 Scheduler Interface
✔ SchedulerManager 唯一入口
✔ 当前实现 Unix Scheduler
✔ 后续可扩展 Windows/macOS

---

## Task
✔ Task 平台无关
✔ Task 持久化
✔ 程序重启恢复

---

## Runtime
✔ Scheduler 调用 AgentRuntime
✔ 不绕过 Context
✔ 不绕过 Memory
✔ 不绕过 Summary
✔ 不绕过 Tool Loop

---

## CLI
✔ 创建任务
✔ 更新任务
✔ 删除任务
✔ 启用
✔ 禁用
✔ 手动触发
✔ 查询

---

## Error
✔ 非法 Cron
✔ Session 不存在
✔ Scheduler 启动失败
✔ Cron 执行失败
全部正确处理。

---

## README
确认 Step7 全部完成。不要实现 Step8。

---

# Forbidden

禁止新增：Windows Scheduler、macOS LaunchAgent、Workspace、Approval、Skill。仅保留跨平台接口，并实现 Unix 后端。

---

完成全部验收后，仅输出：
```
Step7 completed successfully.
```