"""Canvas LMS configuration - config/canvas.json.

Optional config: when absent or the token is empty, Canvas tools are not
registered (the runtime starts normally, like Shuiyuan without an API key).
The token is a user-generated Canvas access token (profile > Settings >
Approved Integrations), scoped to the user - no jAccount SSO automation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

CANVAS_CONFIG_PATH = Path("config/canvas.json")
# Tongji Canvas uses the standard Canvas REST API.  Keeping the URL editable
# still supports a student's department-specific or self-hosted Canvas site.
DEFAULT_CANVAS_BASE_URL = "https://canvas.tongji.edu.cn"


class CanvasConfigError(Exception):
    """Raised when config/canvas.json is present but malformed."""


@dataclass
class CanvasConfig:
    base_url: str = DEFAULT_CANVAS_BASE_URL
    token: str = ""

    @property
    def hasToken(self) -> bool:
        return bool(self.token.strip()) and not self.token.strip().startswith("YOUR_")


def loadCanvasConfig() -> CanvasConfig:
    """Load config/canvas.json. Returns defaults (empty token) if missing."""
    if not CANVAS_CONFIG_PATH.is_file():
        return CanvasConfig()
    try:
        raw = json.loads(CANVAS_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise CanvasConfigError(f"{CANVAS_CONFIG_PATH} is not valid JSON: {e}")
    if not isinstance(raw, dict):
        raise CanvasConfigError(f"{CANVAS_CONFIG_PATH} must be a JSON object")
    return CanvasConfig(
        base_url=str(raw.get("base_url", DEFAULT_CANVAS_BASE_URL)).rstrip("/"),
        token=str(raw.get("token", "")),
    )


def saveCanvasConfig(config: CanvasConfig) -> None:
    """Save config/canvas.json."""
    CANVAS_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CANVAS_CONFIG_PATH.write_text(
        json.dumps({
            "base_url": config.base_url,
            "token": config.token,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
