from __future__ import annotations

from threading import Event
from typing import Any, Callable

from agent.workflows.Workflow import WorkflowAborted, WorkflowContext, WorkflowSpec
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.RunStore import RunStore


class WorkflowRunner:
    """Run a registered workflow with one lifecycle and budget boundary."""

    def __init__(
        self,
        registry: WorkflowRegistry,
        run_store: RunStore | None = None,
        *,
        read_only_only: bool = False,
    ) -> None:
        self._registry = registry
        self._run_store = run_store
        self._read_only_only = read_only_only

    def run(
        self,
        workflow_id: str,
        input_data: Any,
        *,
        owner_id: str = "",
        owner_type: str = "session",
        abort_event=None,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> Any:
        spec = self._registry.validateForExecution(
            workflow_id, read_only_only=self._read_only_only
        )
        def sink(event: dict[str, Any]) -> None:
            if self._run_store is not None:
                self._run_store.event(context.run_id, event)
            if event_sink is not None:
                event_sink(event)

        context = WorkflowContext(
            owner_id=owner_id,
            owner_type=owner_type,
            abort_event=abort_event or Event(),
            budget={"max_tool_calls": spec.max_tool_calls},
            event_sink=sink,
        )
        if self._run_store is not None:
            self._run_store.start(context.run_id, owner_id, owner_type, workflow_id)
        context.emit("run.started", workflow_id=workflow_id)
        try:
            context.emit("run.phase", phase="plan")
            result = spec.run(input_data, context)
            context.checkAborted()
            context.emit("run.completed", workflow_id=workflow_id)
            if self._run_store is not None:
                self._run_store.finish(context.run_id, "completed", result=result)
            return result
        except WorkflowAborted:
            context.emit("run.aborted", workflow_id=workflow_id)
            if self._run_store is not None:
                self._run_store.finish(context.run_id, "aborted")
            raise
        except Exception as exc:
            context.emit("run.failed", workflow_id=workflow_id, error=str(exc))
            if self._run_store is not None:
                self._run_store.finish(context.run_id, "failed", error=str(exc))
            raise
