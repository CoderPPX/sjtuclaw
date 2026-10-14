"""Config router — read/write the user-editable config files:
config/models.json, config/runtime.json, config/soul.md, and the per-entry
WebGUI appearance files.

These endpoints let the Settings UI persist changes to the real config files.
Writes take effect immediately for ContextBuilder (soul) and RuntimeConfig
(runtime.json) via reload(); model changes apply on next LLM client
construction (see runtime bridge).

The system prompt is deliberately absent: it ships with the code
(agent/context/system_prompt.md), because it names real tools and carries the
homework-safety boundaries.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.context.RuntimeConfig import RuntimeConfig, RuntimeConfigError
from agent.persistence import atomicWriteJson, atomicWriteText
from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError
from agent.providers.ModelConfig import ModelReference, ProviderConfig
from agent.shell import DiscoveredShell, discoverShells
from app.webgui.UiConfig import UiConfigConflict, UiConfigError, loadUiConfig, saveUiPreferences

CONFIG_DIR = Path("config")
MODELS_PATH = CONFIG_DIR / "models.json"
RUNTIME_PATH = CONFIG_DIR / "runtime.json"
SOUL_PATH = CONFIG_DIR / "soul.md"


class ModelsConfig(BaseModel):
    version: Literal[3] = 3
    default: ModelReference
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)


class RuntimeConfigPayload(BaseModel):
    context_compaction_threshold: int = 4000
    keep_recent_turns: int = 8
    compaction_target_ratio: float = 0.8
    max_tool_result_context_tokens: int = 8192
    max_tool_result_chars: int = 8000
    max_tool_calls_per_run: int = Field(default=64, ge=1, strict=True)
    shell: str | None = None


class ShellOption(BaseModel):
    name: str
    path: str
    family: str
    version: str = ""


class PersonalizeConfig(BaseModel):
    soul: str = ""


class UiPreferencesConfig(BaseModel):
    # The browser and desktop window share the Gateway but intentionally keep
    # independent preference files.
    entry: Literal["webgui", "webserver"] = "webserver"
    default_theme: str | None = None
    default_accent: str | None = None
    default_locale: str | None = None
    expected_revision: int | None = None


class ConfigRouter:
    """Holds references to runtime components so writes can trigger reloads."""

    def __init__(self, context_builder: Any = None, runtime_config: Any = None,
                 model_reloader: Any = None, shell_reloader: Any = None,
                 model_catalog: ModelCatalog | None = None) -> None:
        self._context_builder = context_builder
        self._runtime_config = runtime_config
        self._model_reloader = model_reloader
        self._shell_reloader = shell_reloader
        self._model_catalog = model_catalog

    def createRouter(self) -> APIRouter:
        router = APIRouter(prefix="/config", tags=["config"])

        @router.get("/models", response_model=ModelsConfig)
        async def getModels() -> ModelsConfig:
            try:
                catalog = self._model_catalog or ModelCatalog(MODELS_PATH)
                return ModelsConfig.model_validate(catalog.configDict())
            except ModelCatalogError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error

        @router.get("/models/catalog")
        async def getModelCatalog() -> dict[str, Any]:
            try:
                catalog = self._model_catalog or ModelCatalog(MODELS_PATH)
                return catalog.catalogDict()
            except ModelCatalogError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error

        @router.put("/models", response_model=ModelsConfig)
        async def putModels(cfg: ModelsConfig) -> ModelsConfig:
            try:
                if self._model_catalog is not None:
                    self._model_catalog.replace(cfg.model_dump(mode="json"), persist=True)
                    if self._model_reloader is not None:
                        self._model_reloader()
                else:
                    candidate = ModelCatalog(MODELS_PATH)
                    candidate.replace(cfg.model_dump(mode="json"), persist=True)
                    if self._model_reloader is not None:
                        self._model_reloader()
                return cfg
            except ModelCatalogError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error

        @router.get("/runtime", response_model=RuntimeConfigPayload)
        async def getRuntime() -> RuntimeConfigPayload:
            return RuntimeConfigPayload(**self._readJson(RUNTIME_PATH, {}))

        @router.put("/runtime", response_model=RuntimeConfigPayload)
        async def putRuntime(cfg: RuntimeConfigPayload) -> RuntimeConfigPayload:
            previous = self._readJson(RUNTIME_PATH, {})
            merged = {**previous, **cfg.model_dump()}
            merged.pop("max_tool_calls_per_turn", None)
            try:
                RuntimeConfig.validate(merged)
            except RuntimeConfigError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            self._writeJson(RUNTIME_PATH, merged)
            if self._runtime_config is not None:
                self._runtime_config.reload()
            if self._shell_reloader is not None and previous.get("shell") != cfg.shell:
                self._shell_reloader()
            return cfg

        @router.get("/shells", response_model=list[ShellOption])
        async def getShells() -> list[ShellOption]:
            """Shells discoverable on this host (for the settings UI selector)."""
            return [ShellOption(name=s.name, path=s.path, family=s.family,
                                version=s.version) for s in discoverShells()]

        @router.get("/personalize", response_model=PersonalizeConfig)
        async def getPersonalize() -> PersonalizeConfig:
            return PersonalizeConfig(soul=self._readText(SOUL_PATH))

        @router.put("/personalize", response_model=PersonalizeConfig)
        async def putPersonalize(cfg: PersonalizeConfig) -> PersonalizeConfig:
            atomicWriteText(SOUL_PATH, cfg.soul)
            if self._context_builder is not None:
                try:
                    self._context_builder.reload()
                except Exception:
                    pass
            return cfg

        @router.get("/ui")
        async def getUi(entry: Literal["webgui", "webserver"] = "webserver") -> dict[str, Any]:
            """Return the validated theme/accent config for one UI entry."""
            try:
                from dataclasses import asdict
                return asdict(loadUiConfig(entry))
            except UiConfigError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e

        @router.put("/ui")
        async def putUi(cfg: UiPreferencesConfig) -> dict[str, Any]:
            """Persist UI preferences without accepting unknown values."""
            if cfg.default_theme is None and cfg.default_accent is None \
                    and cfg.default_locale is None:
                raise HTTPException(status_code=400, detail="At least one UI preference is required")
            try:
                from dataclasses import asdict
                result = saveUiPreferences(
                    cfg.entry,
                    default_theme=cfg.default_theme,
                    default_accent=cfg.default_accent,
                    default_locale=cfg.default_locale,
                    expected_revision=cfg.expected_revision,
                )
                if cfg.default_locale is not None and cfg.entry == "webgui":
                    # The web page reloads itself; only the Qt shell needs a
                    # nudge to rebuild its native menus in the new language.
                    from app.runtime import notifyLocaleChanged
                    notifyLocaleChanged()
                return asdict(result)
            except UiConfigConflict as e:
                raise HTTPException(status_code=409, detail=str(e)) from e
            except UiConfigError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e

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
        atomicWriteJson(path, data)

    @staticmethod
    def _readText(path: Path) -> str:
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""
