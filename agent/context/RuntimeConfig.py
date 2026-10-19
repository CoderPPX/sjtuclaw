
from agent.UserMessages import LocalizedText, fieldDescriptor
import json
from pathlib import Path

from agent.shell import isShellAvailable

CONFIG_PATH = Path("config/runtime.json")


class RuntimeConfigError(Exception):
    """Raised when runtime configuration loading fails."""
    pass


class RuntimeConfig:
    """Runtime configuration loaded from config/runtime.json."""

    def __init__(self) -> None:
        if not CONFIG_PATH.exists():
            raise RuntimeConfigError(LocalizedText('errors.configInvalid', f"{CONFIG_PATH} not found"))

        try:
            with open(CONFIG_PATH, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            raise RuntimeConfigError(LocalizedText('errors.configInvalid', f"{CONFIG_PATH} is not valid JSON: {e}"))

        self._apply(data)

    def _apply(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise RuntimeConfigError(LocalizedText('errors.configInvalid', f"{CONFIG_PATH} must be a JSON object"))

        self._keep_recent_turns = 4
        self._max_retries = self._nonNegativeInt(data.get("max_retries", 3), "max_retries")
        self._compaction_target_ratio = 0.8
        self._command_timeout_seconds = self._positiveInt(data.get("command_timeout_seconds", 60), "command_timeout_seconds")
        if self._command_timeout_seconds > 3600:
            raise RuntimeConfigError(LocalizedText('runtime.timeoutTooLarge', "command_timeout_seconds must be <= 3600"))

        shell = data.get("shell")
        if shell is not None:
            if not isinstance(shell, str) or not shell.strip():
                raise RuntimeConfigError(
                    LocalizedText('errors.configInvalid', "'shell' must be a non-empty string (or omitted for auto)")
                )
            shell = shell.strip()
            if not isShellAvailable(shell):
                raise RuntimeConfigError(
                    LocalizedText('errors.shellUnavailable', f"configured shell '{shell}' is not available on this "
                    f"platform; remove the 'shell' field for auto-discovery")
                )
        self._shell = shell

        self._max_model_requests_per_run = self._positiveInt(
            data.get("max_model_requests_per_run", 64),
            "max_model_requests_per_run",
        )
        self._max_tool_calls_per_run = self._positiveInt(
            data.get("max_tool_calls_per_run", 64),
            "max_tool_calls_per_run",
        )
        self._max_total_tokens_per_run = self._nonNegativeInt(
            data.get("max_total_tokens_per_run", 0),
            "max_total_tokens_per_run",
        )
        self._max_concurrent_runs = self._positiveInt(
            data.get("max_concurrent_runs", 16),
            "max_concurrent_runs",
        )
        self._model_request_timeout_seconds = self._positiveInt(
            data.get("model_request_timeout_seconds", 600),
            "model_request_timeout_seconds",
        )
        self._agent_run_timeout_seconds = self._positiveInt(
            data.get("agent_run_timeout_seconds", 3600),
            "agent_run_timeout_seconds",
        )

    @staticmethod
    def _positiveInt(value, name: str) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise RuntimeConfigError(LocalizedText('validation.positive', f"'{name}' must be a positive integer", field=fieldDescriptor(name)))
        return value

    @staticmethod
    def _nonNegativeInt(value, name: str) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RuntimeConfigError(LocalizedText('errors.nonNegative', f"'{name}' must be a non-negative integer", field=fieldDescriptor(name)))
        return value

    @classmethod
    def validate(cls, data: dict) -> None:
        candidate = object.__new__(cls)
        candidate._apply(data)

    def reload(self) -> None:
        """Publish an entire validated snapshot; failed reload keeps old values."""
        candidate = RuntimeConfig()
        self.__dict__.update(candidate.__dict__)

    @property
    def maxRetries(self) -> int:
        return self._max_retries

    @property
    def commandTimeoutSeconds(self) -> int:
        return self._command_timeout_seconds

    @property
    def keepRecentTurns(self) -> int:
        return self._keep_recent_turns

    @property
    def compactionTargetRatio(self) -> float:
        return self._compaction_target_ratio

    @property
    def shell(self) -> str | None:
        """Configured shell name, or None for platform auto-discovery.

        When set, the named shell was verified installed at load time.
        """
        return self._shell

    @property
    def maxModelRequestsPerRun(self) -> int:
        return self._max_model_requests_per_run

    @property
    def maxToolCallsPerRun(self) -> int:
        return self._max_tool_calls_per_run

    @property
    def maxTotalTokensPerRun(self) -> int:
        return self._max_total_tokens_per_run

    @property
    def maxConcurrentRuns(self) -> int:
        return self._max_concurrent_runs

    @property
    def modelRequestTimeoutSeconds(self) -> int:
        return self._model_request_timeout_seconds

    @property
    def agentRunTimeoutSeconds(self) -> int:
        return self._agent_run_timeout_seconds
