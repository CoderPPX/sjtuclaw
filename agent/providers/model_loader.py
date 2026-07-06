import json
from pathlib import Path

from agent.providers.model_config import ModelConfig

CONFIG_PATH = Path("config/models.json")


class ModelLoadError(Exception):
    """Raised when model configuration loading fails."""
    pass


def loadModel(name: str | None = None) -> ModelConfig:
    """Load a model configuration from config/models.json.

    Args:
        name: The model key to load. If None, loads the default model.

    Returns:
        A ModelConfig instance.

    Raises:
        ModelLoadError: If the config file is missing, malformed, or the
            requested model does not exist.
    """
    if not CONFIG_PATH.exists():
        raise ModelLoadError(f"config/models.json not found")

    try:
        with open(CONFIG_PATH, "r") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ModelLoadError(f"config/models.json is not valid JSON: {e}")

    if not isinstance(data, dict):
        raise ModelLoadError("config/models.json must be a JSON object")

    models = data.get("models")
    if not isinstance(models, dict):
        raise ModelLoadError("config/models.json must contain a 'models' dictionary")

    if name is None:
        default = data.get("default")
        if not default:
            raise ModelLoadError("default model not found")
        name = default

    model_data = models.get(name)
    if model_data is None:
        raise ModelLoadError(f"default model {name} not found")

    required_fields = ["type", "base_url", "api_key", "model"]
    for field in required_fields:
        if field not in model_data:
            raise ModelLoadError(f"model '{name}' is missing field '{field}'")

    return ModelConfig(**model_data)
