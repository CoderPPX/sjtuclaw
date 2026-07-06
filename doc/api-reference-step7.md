# SJTUClaw API Reference —— Step 7

## agent.scheduler.scheduler

### `Scheduler` (abstract)

平台无关的调度器抽象接口。

```python
class Scheduler(ABC):
    @abstractmethod
    def start(self) -> None: ...
    @abstractmethod
    def stop(self) -> None: ...
    @abstractmethod
    def createTask(self, task: SchedulerTask) -> None: ...
    @abstractmethod
    def updateTask(self, task: SchedulerTask) -> None: ...
    @abstractmethod
    def deleteTask(self, task_id: str) -> None: ...
    @abstractmethod
    def enableTask(self, task_id: str) -> None: ...
    @abstractmethod
    def disableTask(self, task_id: str) -> None: ...
    @abstractmethod
    def triggerTask(self, task_id: str) -> None: ...
    @abstractmethod
    def listTasks(self) -> list[SchedulerTask]: ...
```

## agent.scheduler.task

### `SchedulerTask`

平台无关的定时任务定义。

```python
class SchedulerTask:
    def __init__(
        self,
        session_id: str,
        name: str,
        prompt: str,
        cron_expression: str,
        enabled: bool = True,
        task_id: str | None = None,
    ) -> None

    # Properties
    task_id: str           # UUID
    session_id: str        # 绑定的 Session
    name: str              # getter & setter
    prompt: str            # getter & setter
    cron_expression: str   # getter & setter
    enabled: bool          # getter & setter
    created_at: datetime
    updated_at: datetime

    # Methods
    def touch(self) -> None
    def toDict(self) -> dict
    @classmethod def fromDict(cls, data: dict) -> SchedulerTask
```

## agent.scheduler.scheduler_store

### `SchedulerStore`

Task JSON 持久化。

```python
class SchedulerStore:
    def __init__(self) -> None
    def save(self, task: SchedulerTask) -> None
    def load(self, task_id: str) -> SchedulerTask | None
    def delete(self, task_id: str) -> None
    def list(self) -> list[SchedulerTask]
```

## agent.scheduler.cron_scheduler

### `CronScheduler`

基于 APScheduler 的 Unix Cron 实现。

```python
class CronScheduler(Scheduler):
    def __init__(self, trigger_callback: Callable[[SchedulerTask], None]) -> None
    # 实现 Scheduler 所有抽象方法
    # 非法 cron → ValueError
```

## agent.scheduler.scheduler_manager

### `SchedulerManager`

调度器统一入口。

```python
class SchedulerManager:
    def __init__(self, agent_runtime: AgentRuntime, session_manager: SessionManager) -> None
    def start(self) -> None
    def stop(self) -> None
    def createTask(self, session_id, name, prompt, cron_expression) -> SchedulerTask
    def updateTask(self, task_id, name=None, prompt=None, cron_expression=None, enabled=None) -> bool
    def deleteTask(self, task_id: str) -> bool
    def enableTask(self, task_id: str) -> bool
    def disableTask(self, task_id: str) -> bool
    def triggerTask(self, task_id: str) -> bool
    def listTasks(self) -> list[SchedulerTask]
```

## CLI 命令

| 命令 | 说明 |
|------|------|
| `/schedule create <name> <cron> <prompt>` | 创建定时任务 |
| `/schedule delete <id>` | 删除任务 |
| `/schedule enable <id>` | 启用任务 |
| `/schedule disable <id>` | 禁用任务 |
| `/schedule list` | 列出所有任务 |
| `/schedule trigger <id>` | 手动触发任务 |
