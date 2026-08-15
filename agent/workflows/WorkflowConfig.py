from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar


DEFAULT_DEEPSEARCH_CONFIG: dict[str, int] = {
    "max_queries": 5,
    "max_topics_per_query": 2,
    "max_topics": 8,
    "max_rounds": 2,
    "max_workers": 3,
    "max_tool_calls": 32,
    "agents_per_round": 4,
    "posts_per_topic": 5,
    "max_read_length": 600,
    "stagger_ms": 900,
}


@dataclass(frozen=True)
class DeepSearchPolicy:
    """Runtime-enforced DeepSearch limits; config cannot raise these caps."""

    max_queries: int = 5
    max_topics_per_query: int = 2
    max_topics: int = 8
    max_rounds: int = 2
    max_workers: int = 3
    max_tool_calls: int = 32
    max_text_length: int = 1000
    # Agent-centric round knobs (mirror the Shuiyuan Deep Research extension):
    #   agents_per_round - max agents fanning out per round;
    #   posts_per_topic  - max posts each agent reads per topic;
    #   max_read_length  - per-post char cap in an agent's digest material;
    #   stagger_ms       - delay between agent starts to stay gentle on the
    #                      forum's rate limit.
    agents_per_round: int = 4
    posts_per_topic: int = 5
    max_read_length: int = 600
    stagger_ms: int = 900

    HARD_MAX: ClassVar[dict[str, int]] = {
        "max_queries": 5,
        "max_topics_per_query": 2,
        "max_topics": 8,
        "max_rounds": 2,
        "max_workers": 3,
        "max_tool_calls": 32,
        "agents_per_round": 5,
        "posts_per_topic": 8,
        "max_read_length": 2000,
        "stagger_ms": 5000,
    }

    @classmethod
    def fromConfig(cls, config: dict[str, int] | None = None) -> "DeepSearchPolicy":
        values = dict(DEFAULT_DEEPSEARCH_CONFIG)
        for key, value in (config or {}).items():
            if key in values and isinstance(value, int) and value > 0:
                values[key] = min(value, cls.HARD_MAX[key])
        return cls(**values)

    def validateText(self, value: str, field_name: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError(f"{field_name} must not be empty")
        if len(text) > self.max_text_length:
            raise ValueError(
                f"{field_name} exceeds the {self.max_text_length}-character limit"
            )
        return text


def loadWorkflowConfig(path: Path | None = None) -> dict[str, int]:
    """Load optional workflow limits without making runtime startup fragile."""
    config_path = path or Path("config/workflows/shuiyuan-deepsearch.json")
    if path is None and not config_path.is_file():
        # The tracked example documents the contract; absent local config uses
        # the same safe defaults without requiring a copy step.
        config_path = Path("config/workflows/shuiyuan-deepsearch.example.json")
    values = dict(DEFAULT_DEEPSEARCH_CONFIG)
    if not config_path.is_file():
        return values
    try:
        raw: Any = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return values
    if not isinstance(raw, dict):
        return values
    for key, default in values.items():
        value = raw.get(key, default)
        if isinstance(value, int) and value > 0:
            values[key] = value
    # Protect the workflow's safety boundary even if a local config is edited.
    for key, cap in DeepSearchPolicy.HARD_MAX.items():
        values[key] = min(values[key], cap)
    return values
