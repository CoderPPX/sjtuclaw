"""ComfyUI integration (external image generation service).

The client talks to a self-hosted ComfyUI server's built-in HTTP API
(``POST /upload/image``, ``POST /prompt``, ``GET /history/{id}``,
``GET /view``). Workflow graphs are user-provided API-format JSON files
paired with a binding manifest in config/comfyui.json, so adding a new
pipeline (SDXL, Flux, Qwen-Image-Edit, ...) needs no code changes.
"""

from agent.integrations.comfyui.ComfyUIConfig import (
    ComfyUIConfig,
    ComfyUIConfigError,
    ComfyUITemplateConfig,
    loadComfyUIConfig,
)

__all__ = [
    "ComfyUIConfig",
    "ComfyUIConfigError",
    "ComfyUITemplateConfig",
    "loadComfyUIConfig",
]
