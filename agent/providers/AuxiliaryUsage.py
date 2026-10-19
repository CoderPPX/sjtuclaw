"""Run-local accounting for auxiliary calls, also propagated into worker threads."""
from contextvars import ContextVar
from typing import Any
from pydantic_ai import CancellationToken

auxiliaryUsage: ContextVar[list[dict[str, Any]] | None] = ContextVar('auxiliary_usage', default=None)
auxiliaryCancellation: ContextVar[CancellationToken | None] = ContextVar('auxiliary_cancellation', default=None)
