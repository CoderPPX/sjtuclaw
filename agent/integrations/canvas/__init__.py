"""Canvas LMS integration.

See ``CanvasConfig`` for configuration and ``CanvasClient`` for the REST client.
PydanticAI tool functions live in ``agent.tools.AsyncCanvasToolset``.
"""

from agent.integrations.canvas.CanvasConfig import CanvasConfig, CanvasConfigError, loadCanvasConfig
from agent.integrations.canvas.CanvasClient import CanvasClient, CanvasError

__all__ = [
    "CanvasConfig",
    "CanvasConfigError",
    "loadCanvasConfig",
    "CanvasClient",
    "CanvasError",
]
