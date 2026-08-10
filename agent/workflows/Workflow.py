from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event
from typing import Any, Callable
import uuid


@dataclass(frozen=True)
class WorkflowSpec:
    workflow_id: str
    description: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    max_tool_calls: int = 32
    max_concurrency: int = 3
    read_only: bool = True
    allowed_operations: frozenset[str] = field(default_factory=frozenset)
    run: Callable[[Any, "WorkflowContext"], Any] | None = None

    def unsafeCapabilities(self) -> frozenset[str]:
        """Capabilities that cannot be exposed by a read-only workflow."""
        return frozenset(
            capability
            for capability in self.capabilities
            if capability.endswith((".write", ".shell"))
            or capability in {"workspace.write", "workspace.shell"}
        )


@dataclass
class WorkflowContext:
    owner_id: str = ""
    owner_type: str = "session"
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    abort_event: Event = field(default_factory=Event)
    budget: dict[str, int] = field(default_factory=dict)
    event_sink: Callable[[dict[str, Any]], None] | None = None
    used_tool_calls: int = 0

    def emit(self, event_type: str, **payload: Any) -> None:
        if self.event_sink is not None:
            self.event_sink({
                "type": event_type,
                "run_id": self.run_id,
                "owner_id": self.owner_id,
                **payload,
            })

    def checkAborted(self) -> None:
        if self.abort_event.is_set():
            raise WorkflowAborted("Workflow aborted")

    def consumeToolCall(self, count: int = 1) -> None:
        self.checkAborted()
        self.used_tool_calls += count
        limit = self.budget.get("max_tool_calls")
        if limit is not None and self.used_tool_calls > limit:
            raise WorkflowBudgetExceeded(f"Workflow tool-call budget exceeded ({limit})")


class WorkflowAborted(RuntimeError):
    """Raised when the run's cooperative abort event is set."""


class WorkflowBudgetExceeded(RuntimeError):
    """Raised when a workflow exceeds its declared bounded budget."""


class WorkflowPolicyError(RuntimeError):
    """Raised when a workflow violates its declared safety contract."""
