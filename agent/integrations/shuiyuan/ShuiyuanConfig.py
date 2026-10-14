"""Shuiyuan (SJTU Discourse) configuration - config/shuiyuan.json."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

SHUIYUAN_CONFIG_PATH = Path("config/shuiyuan.json")


class ShuiyuanConfigError(Exception):
    """Raised when the Shuiyuan config is missing or invalid."""


@dataclass
class ShuiyuanConfig:
    site_url: str = "https://shuiyuan.sjtu.edu.cn"
    api_key: str = ""
    api_username: str = ""
    client_id: str = ""
    avatar_size: int = 240

    @property
    def hasApiKey(self) -> bool:
        return bool(self.api_key.strip())


def loadShuiyuanConfig() -> ShuiyuanConfig:
    """Load config/shuiyuan.json. Returns defaults (empty key) if missing."""
    if not SHUIYUAN_CONFIG_PATH.is_file():
        return ShuiyuanConfig()
    try:
        raw = json.loads(SHUIYUAN_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ShuiyuanConfig()
    if not isinstance(raw, dict):
        return ShuiyuanConfig()
    try:
        avatar_size = int(raw.get("avatar_size", 240))
    except (TypeError, ValueError):
        avatar_size = 240
    return ShuiyuanConfig(
        site_url=str(raw.get("site_url", "https://shuiyuan.sjtu.edu.cn")),
        api_key=str(raw.get("api_key", "")),
        api_username=str(raw.get("api_username", "")),
        client_id=str(raw.get("client_id", "")),
        avatar_size=avatar_size,
    )


def saveShuiyuanConfig(config: ShuiyuanConfig) -> None:
    """Save config/shuiyuan.json."""
    SHUIYUAN_CONFIG_PATH.write_text(
        json.dumps({
            "site_url": config.site_url,
            "api_key": config.api_key,
            "api_username": config.api_username,
            "client_id": config.client_id,
            "avatar_size": config.avatar_size,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
