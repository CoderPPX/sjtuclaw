from __future__ import annotations

import threading

from agent.workflows.Workflow import WorkflowPolicyError, WorkflowSpec


MAX_WORKFLOW_TOOL_CALLS = 256
MAX_WORKFLOW_CONCURRENCY = 16


class WorkflowRegistry:
    """Discoverable collection of workflow specifications."""

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowSpec] = {}
        # Registries are rebuilt from a worker thread (credential hot-reload)
        # while the event loop reads them.
        self._lock = threading.RLock()

    def register(self, spec: WorkflowSpec) -> None:
        if not spec.workflow_id.strip():
            raise ValueError("Workflow id cannot be empty")
        if spec.run is None:
            raise ValueError(f"Workflow has no runner: {spec.workflow_id}")
        if spec.max_tool_calls < 1 or spec.max_tool_calls > MAX_WORKFLOW_TOOL_CALLS:
            raise ValueError(
                f"Workflow {spec.workflow_id} max_tool_calls must be between 1 and {MAX_WORKFLOW_TOOL_CALLS}"
            )
        if spec.max_concurrency < 1 or spec.max_concurrency > MAX_WORKFLOW_CONCURRENCY:
            raise ValueError(
                f"Workflow {spec.workflow_id} max_concurrency must be between 1 and {MAX_WORKFLOW_CONCURRENCY}"
            )
        if spec.read_only and spec.unsafeCapabilities():
            raise ValueError(
                f"Read-only workflow {spec.workflow_id} declares unsafe capabilities: "
                f"{sorted(spec.unsafeCapabilities())}"
            )
        with self._lock:
            if spec.workflow_id in self._workflows:
                raise ValueError(f"Workflow already registered: {spec.workflow_id}")
            self._workflows[spec.workflow_id] = spec

    def replace(self, spec: WorkflowSpec) -> None:
        """Validate before publishing a newly configured implementation."""
        candidate = WorkflowRegistry()
        candidate.register(spec)
        with self._lock:
            self._workflows[spec.workflow_id] = spec

    def snapshot(self) -> WorkflowRegistry:
        """Keep an executing conversation bound to its initial workflow clients."""
        result = WorkflowRegistry()
        with self._lock:
            result._workflows = self._workflows.copy()
        return result

    def get(self, workflow_id: str) -> WorkflowSpec | None:
        with self._lock:
            return self._workflows.get(workflow_id)

    def validateForExecution(self, workflow_id: str, *, read_only_only: bool = False) -> WorkflowSpec:
        spec = self.get(workflow_id)
        if spec is None:
            raise WorkflowPolicyError(f"Workflow not found: {workflow_id}")
        if read_only_only and (not spec.read_only or spec.unsafeCapabilities()):
            raise WorkflowPolicyError(
                f"Workflow {workflow_id} is not available through a read-only boundary"
            )
        return spec

    def listAll(self) -> list[WorkflowSpec]:
        with self._lock:
            return list(self._workflows.values())
