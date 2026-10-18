"""Shuiyuan (SJTU Discourse) configuration - config/shuiyuan.json."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

from agent.persistence import atomicWriteJson
from agent.UserMessages import LocalizedText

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
    if not SHUIYUAN_CONFIG_PATH.exists() and not SHUIYUAN_CONFIG_PATH.is_symlink():
        return ShuiyuanConfig()
    try:
        raw = json.loads(SHUIYUAN_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ShuiyuanConfigError(LocalizedText("errors.configInvalid", "Couldn't read valid Shuiyuan configuration.")) from error
    if not isinstance(raw, dict):
        raise ShuiyuanConfigError(LocalizedText("errors.configInvalid", "Shuiyuan configuration must be a JSON object."))
    values: dict[str, str] = {}
    for key, default in (("site_url", "https://shuiyuan.sjtu.edu.cn"), ("api_key", ""), ("api_username", ""), ("client_id", "")):
        value = raw.get(key, default)
        if not isinstance(value, str):
            raise ShuiyuanConfigError(LocalizedText("errors.configInvalid", f"Shuiyuan {key} must be a string."))
        values[key] = value
    if not values["site_url"].strip():
        raise ShuiyuanConfigError(LocalizedText("errors.configInvalid", "Shuiyuan site_url must not be empty."))
    avatar_size = raw.get("avatar_size", 240)
    if isinstance(avatar_size, bool) or not isinstance(avatar_size, int) or avatar_size < 1:
        raise ShuiyuanConfigError(LocalizedText("errors.configInvalid", "Shuiyuan avatar_size must be a positive integer."))
    return ShuiyuanConfig(**values, avatar_size=avatar_size)


def saveShuiyuanConfig(config: ShuiyuanConfig) -> None:
    """Save config/shuiyuan.json."""
    atomicWriteJson(SHUIYUAN_CONFIG_PATH, {
        "site_url": config.site_url,
        "api_key": config.api_key,
        "api_username": config.api_username,
        "client_id": config.client_id,
        "avatar_size": config.avatar_size,
    })
