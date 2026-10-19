"""Immutable execution settings; hot updates only affect subsequent runs."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RunPolicy:
    max_retries: int = 3
    max_model_requests: int = 64
    max_tool_calls: int = 64
    max_total_tokens: int = 0
    model_timeout: int = 600
    run_timeout: int = 3600
    shell: str | None = None
    command_timeout: int = 60

    @classmethod
    def capture(cls, config: Any) -> RunPolicy:
        if config is None:
            return cls()
        return cls(
            max_retries=getattr(config, "maxRetries", 3),
            max_model_requests=getattr(config, "maxModelRequestsPerRun", 64),
            max_tool_calls=getattr(config, "maxToolCallsPerRun", 64),
            max_total_tokens=getattr(config, "maxTotalTokensPerRun", 0),
            model_timeout=getattr(config, "modelRequestTimeoutSeconds", 600),
            run_timeout=getattr(config, "agentRunTimeoutSeconds", 3600),
            shell=getattr(config, "shell", None),
            command_timeout=getattr(config, "commandTimeoutSeconds", 60),
        )
