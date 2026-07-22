"""Feishu bot configuration (config/feishu.json, gitignored)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json


FEISHU_CONFIG_PATH = Path("config/feishu.json")


class FeishuConfigError(Exception):
    """Raised when the Feishu config is missing or invalid."""


@dataclass
class FeishuConfig:
    app_id: str
    app_secret: str
    workspace_dir: str = "data/feishu_workspaces"


def loadFeishuConfig() -> FeishuConfig:
    """Load config/feishu.json. Raises FeishuConfigError if missing/invalid."""
    if not FEISHU_CONFIG_PATH.exists():
        raise FeishuConfigError(
            f"{FEISHU_CONFIG_PATH} not found; copy config/feishu.example.json "
            "and fill in app_id/app_secret"
        )
    try:
        raw = json.loads(FEISHU_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise FeishuConfigError(f"Failed to read feishu config: {e}") from e
    if not isinstance(raw, dict):
        raise FeishuConfigError("feishu config must be a JSON object")
    app_id = str(raw.get("app_id", "")).strip()
    app_secret = str(raw.get("app_secret", "")).strip()
    if not app_id or not app_secret:
        raise FeishuConfigError("feishu.json app_id/app_secret must be non-empty")
    return FeishuConfig(
        app_id=app_id,
        app_secret=app_secret,
        workspace_dir=str(raw.get("workspace_dir", "data/feishu_workspaces")),
    )
