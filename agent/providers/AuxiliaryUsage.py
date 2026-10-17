"""Run-local accounting for auxiliary calls, also propagated into worker threads."""
from contextvars import ContextVar
from typing import Any

auxiliaryUsage: ContextVar[list[dict[str, Any]] | None] = ContextVar('auxiliary_usage', default=None)
