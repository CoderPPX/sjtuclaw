import json
from pathlib import Path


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

        max_per_turn = data.get("max_tool_calls_per_turn", 5)
        if not isinstance(max_per_turn, int) or max_per_turn < 1:
            raise RuntimeConfigError(
                "'max_tool_calls_per_turn' must be a positive integer"
            )
        self._max_tool_calls_per_turn = max_per_turn

    def reload(self) -> None:
        """Re-read config/runtime.json from disk (used by Settings)."""
        self.__init__()

    @property
    def context_compaction_threshold(self) -> int:
        return self._context_compaction_threshold

    @property
    def keep_recent_turns(self) -> int:
        return self._keep_recent_turns

    @property
    def max_tool_calls_per_turn(self) -> int:
        """Max tool calls executed per single LLM turn (README §5.8: default 5).

        The agent loop has no total iteration cap; only the per-turn batch is
        bounded.
        """
        return self._max_tool_calls_per_turn
