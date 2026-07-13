from abc import ABC, abstractmethod

from agent.scheduler.SchedulerTask import SchedulerTask


class Scheduler(ABC):
    """Abstract interface for platform-specific schedulers.

    All implementations must inherit this and hide their platform details.
    """

    @abstractmethod
    def start(self) -> None:
        """Start the scheduler."""
        ...

    @abstractmethod
    def stop(self) -> None:
        """Stop the scheduler."""
        ...

    @abstractmethod
    def createTask(self, task: SchedulerTask) -> None:
        """Create a new scheduled task."""
        ...

    @abstractmethod
    def updateTask(self, task: SchedulerTask) -> None:
        """Update an existing scheduled task."""
        ...

    @abstractmethod
    def deleteTask(self, task_id: str) -> None:
        """Delete a scheduled task."""
        ...

    @abstractmethod
    def enableTask(self, task_id: str) -> None:
        """Enable a scheduled task."""
        ...

    @abstractmethod
    def disableTask(self, task_id: str) -> None:
        """Disable a scheduled task."""
        ...

    @abstractmethod
    def listTasks(self) -> list[SchedulerTask]:
        """List all scheduled tasks."""
        ...

    @abstractmethod
    def triggerTask(self, task_id: str) -> None:
        """Manually trigger a task immediately."""
        ...

    @abstractmethod
    def nextRunTime(self, task_id: str):
        """Return the next scheduled fire time, or None."""
        ...
