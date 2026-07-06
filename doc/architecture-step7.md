# SJTUClaw Architecture —— Step 7

## 概述

Step 7 实现了一个跨平台 Scheduler 框架。当前仅实现 Unix Cron（基于 APScheduler），但接口设计支持后续扩展 Windows/macOS 后端。Scheduler 触发时调用 AgentRuntime.run()，完全复用已有 Runtime、Context、Memory、Tool Loop。

## 整体架构

```
CLI ──► SchedulerManager (唯一入口)
            ├──► Scheduler (抽象接口)
            │       └──► CronScheduler (APScheduler封装)
            ├──► SchedulerStore (持久化)
            └──► AgentRuntime.run() (触发执行)
                     └──► Context → Memory → Summary → Tool Loop
```

## 新增模块

```
agent/scheduler/
├── Scheduler.py            # Scheduler 抽象接口
├── SchedulerTask.py                 # SchedulerTask 数据结构
├── SchedulerStore.py      # Task JSON 持久化
├── CronScheduler.py       # Unix Cron 实现
└── SchedulerManager.py    # 调度管理器（唯一入口）
```

## 关键设计决策

1. **抽象接口隔离**：上层代码依赖 `Scheduler` 抽象，不能直接调用 `crontab` 或 `systemctl`
2. **Task 平台无关**：`SchedulerTask` 不保存任何平台特定路径
3. **持久化独立于 Cron**：Task 存储到 `data/tasks/` JSON，不依赖 crontab 作为单一数据源
4. **触发走完整链路**：`SchedulerManager._handleTrigger()` → `AgentRuntime.run()` → Context + Memory + Tool Loop
5. **Session 绑定**：每个 Task 绑定一个 Session，触发时恢复对应 Session 上下文

## 依赖关系

```
CLI → SchedulerManager → Scheduler (CronScheduler) → AgentRuntime
SchedulerManager → SchedulerStore (持久化)
```

- SchedulerManager 是 Runtime 唯一访问点
- CronScheduler 封装所有 APScheduler 细节
- 上层不感知 cron 实现
