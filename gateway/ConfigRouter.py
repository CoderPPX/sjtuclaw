"""Config router — read/write the user-editable config files:
config/models.json, config/runtime.json, config/system_prompt.md, config/soul.md.

These endpoints let the Settings UI persist changes to the real config files.
Writes take effect immediately for ContextBuilder (soul/system_prompt) and
RuntimeConfig (runtime.json) via reload(); model changes apply on next
LLM client construction (see runtime bridge).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

CONFIG_DIR = Path("config")
MODELS_PATH = CONFIG_DIR / "models.json"
RUNTIME_PATH = CONFIG_DIR / "runtime.json"
SYSTEM_PROMPT_PATH = CONFIG_DIR / "system_prompt.md"
SOUL_PATH = CONFIG_DIR / "soul.md"


class ModelsConfig(BaseModel):
    default: str = ""
    models: dict[str, dict[str, Any]] = {}


class RuntimeConfigPayload(BaseModel):
    context_compaction_threshold: int = 4000
    keep_recent_turns: int = 8
    max_tool_calls_per_turn: int = 5


class PersonalizeConfig(BaseModel):
    system_prompt: str = ""
    soul: str = ""


class ConfigRouter:
    """Holds references to runtime components so writes can trigger reloads."""

    def __init__(self, context_builder: Any = None, runtime_config: Any = None,
                 model_reloader: Any = None) -> None:
        self._context_builder = context_builder
        self._runtime_config = runtime_config
        self._model_reloader = model_reloader

    def createRouter(self) -> APIRouter:
        router = APIRouter(prefix="/config", tags=["config"])

        @router.get("/models", response_model=ModelsConfig)
        async def getModels() -> ModelsConfig:
            return ModelsConfig(**self._readJson(MODELS_PATH, {"default": "", "models": {}}))

        @router.put("/models", response_model=ModelsConfig)
        async def putModels(cfg: ModelsConfig) -> ModelsConfig:
            self._writeJson(MODELS_PATH, cfg.model_dump())
            # Rebuild the active LLM client so the new default model takes
            # effect immediately (no restart needed).
            if self._model_reloader is not None:
                try:
                    self._model_reloader()
                except Exception:
                    pass
            return cfg

        @router.get("/runtime", response_model=RuntimeConfigPayload)
        async def getRuntime() -> RuntimeConfigPayload:
            return RuntimeConfigPayload(**self._readJson(RUNTIME_PATH, {}))

        @router.put("/runtime", response_model=RuntimeConfigPayload)
        async def putRuntime(cfg: RuntimeConfigPayload) -> RuntimeConfigPayload:
            self._writeJson(RUNTIME_PATH, cfg.model_dump())
            if self._runtime_config is not None:
                try:
                    self._runtime_config.reload()
                except Exception:
                    pass
            return cfg

        @router.get("/personalize", response_model=PersonalizeConfig)
        async def getPersonalize() -> PersonalizeConfig:
            return PersonalizeConfig(
                system_prompt=self._readText(SYSTEM_PROMPT_PATH),
                soul=self._readText(SOUL_PATH),
            )

        @router.put("/personalize", response_model=PersonalizeConfig)
        async def putPersonalize(cfg: PersonalizeConfig) -> PersonalizeConfig:
            SYSTEM_PROMPT_PATH.write_text(cfg.system_prompt, encoding="utf-8")
            SOUL_PATH.write_text(cfg.soul, encoding="utf-8")
            if self._context_builder is not None:
                try:
                    self._context_builder.reload()
                except Exception:
                    pass
            return cfg

        return router

    @staticmethod
    def _readJson(path: Path, default: dict) -> dict:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return default

    @staticmethod
    def _writeJson(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def _readText(path: Path) -> str:
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""
