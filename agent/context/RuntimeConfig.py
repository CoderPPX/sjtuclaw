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
            raise RuntimeConfigError(f"{CONFIG_PATH} not found")

        try:
            with open(CONFIG_PATH, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            raise RuntimeConfigError(f"{CONFIG_PATH} is not valid JSON: {e}")

        self._apply(data)

    def _apply(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise RuntimeConfigError(f"{CONFIG_PATH} must be a JSON object")

        threshold = data.get("context_compaction_threshold")
        if threshold is None:
            raise RuntimeConfigError(
                f"{CONFIG_PATH} must contain 'context_compaction_threshold'"
            )
        if not isinstance(threshold, int) or threshold <= 0:
            raise RuntimeConfigError(
                f"'context_compaction_threshold' must be a positive integer"
            )
        self._context_compaction_threshold = threshold

        keep = data.get("keep_recent_turns")
        if keep is None:
            raise RuntimeConfigError(
                f"{CONFIG_PATH} must contain 'keep_recent_turns'"
            )
        if not isinstance(keep, int) or keep < 1:
            raise RuntimeConfigError(
                f"'keep_recent_turns' must be a positive integer"
            )
        self._keep_recent_turns = keep

        target_ratio = data.get("compaction_target_ratio", 0.8)
        if (
            not isinstance(target_ratio, (int, float))
            or isinstance(target_ratio, bool)
            or not 0.5 <= float(target_ratio) < 1.0
        ):
            raise RuntimeConfigError(
                "'compaction_target_ratio' must be a number from 0.5 (inclusive) "
                "to 1.0 (exclusive)"
            )
        self._compaction_target_ratio = float(target_ratio)

        tool_result_budget = data.get("max_tool_result_context_tokens", 8192)
        if not isinstance(tool_result_budget, int) or tool_result_budget < 128:
            raise RuntimeConfigError(
                "'max_tool_result_context_tokens' must be an integer >= 128"
            )
        self._max_tool_result_context_tokens = tool_result_budget

        # Per-tool-result character cap enforced inside tools that serialize
        # structured payloads (e.g. the Shuiyuan toolset's _truncate). Char-level
        # guard at the tool layer; max_tool_result_context_tokens is the
        # token-level budget across a whole request.
        tool_result_chars = data.get("max_tool_result_chars", 8000)
        if not isinstance(tool_result_chars, int) or tool_result_chars < 256:
            raise RuntimeConfigError(
                "'max_tool_result_chars' must be an integer >= 256"
            )
        self._max_tool_result_chars = tool_result_chars

        # Shell is optional: when absent, ShellManager auto-discovers the
        # platform default. When present it must name a shell actually
        # installed on this platform (probed via agent.shell discovery) -
        # a misconfigured shell fails fast rather than silently falling back.
        shell = data.get("shell")
        if shell is not None:
            if not isinstance(shell, str) or not shell.strip():
                raise RuntimeConfigError(
                    "'shell' must be a non-empty string (or omitted for auto)"
                )
            shell = shell.strip()
            if not isShellAvailable(shell):
                raise RuntimeConfigError(
                    f"configured shell '{shell}' is not available on this "
                    f"platform; remove the 'shell' field for auto-discovery"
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
            raise RuntimeConfigError(f"'{name}' must be a positive integer")
        return value

    @staticmethod
    def _nonNegativeInt(value, name: str) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RuntimeConfigError(f"'{name}' must be a non-negative integer")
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
    def contextCompactionThreshold(self) -> int:
        return self._context_compaction_threshold

    @property
    def keepRecentTurns(self) -> int:
        return self._keep_recent_turns

    @property
    def compactionTargetRatio(self) -> float:
        """Post-compaction target as a fraction of the trigger threshold."""
        return self._compaction_target_ratio

    @property
    def maxToolResultContextTokens(self) -> int:
        """Maximum combined tool-result tokens exposed in one LLM request."""
        return self._max_tool_result_context_tokens

    @property
    def maxToolResultChars(self) -> int:
        """Per-tool-result character cap enforced inside serializing tools."""
        return self._max_tool_result_chars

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
