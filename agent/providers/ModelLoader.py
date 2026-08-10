from __future__ import annotations

from pathlib import Path

from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError
from agent.providers.ModelConfig import ModelConfig, ModelSelection


CONFIG_PATH = Path("config/models.json")


class ModelLoadError(Exception):
    """Raised when model configuration loading fails."""


def loadModelCatalog(path: Path | str = CONFIG_PATH) -> ModelCatalog:
    try:
        return ModelCatalog(path)
    except ModelCatalogError as error:
        raise ModelLoadError(str(error)) from error


def loadModel(name: str | None = None) -> ModelConfig:
    """Compatibility loader for callers that still expect one flat model.

    Version 1, version 2, and version 3 files are accepted. New runtime code should
    retain a :class:`ModelCatalog` instead of repeatedly calling this helper.
    """
    try:
        catalog = ModelCatalog(CONFIG_PATH)
        if name is None:
            return catalog.resolve().config
        config = catalog.configDict()
        matches: list[ModelSelection] = []
        for provider_id, provider in config["providers"].items():
            if name in provider.get("models", {}):
                matches.append(ModelSelection(
                    provider_id=provider_id,
                    model_name=name,
                ))
        if not matches:
            raise ModelLoadError(f"model '{name}' not found in providers")
        if len(matches) > 1:
            raise ModelLoadError(
                f"model '{name}' is ambiguous; select it with provider_id/model_name"
            )
        return catalog.resolve(matches[0]).config
    except ModelCatalogError as error:
        raise ModelLoadError(str(error)) from error
