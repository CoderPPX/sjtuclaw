from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable



@dataclass(frozen=True)
class IntegrationManifest:
    """Declarative integration contract used by runtime wiring.

    ``register_tools`` receives the process tool registry only after the
    integration has been enabled by its config loader.  It may return a
    diagnostic string, which is useful for startup logs, but registration is
    otherwise side-effect free from the registry's perspective.
    """

    name: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    register_tools: Callable[[Any], str | None] | None = None
    enabled: Callable[[], bool] | None = None


class IntegrationRegistry:
    """Registry for optional external integrations.

    The registry deliberately does not own clients or credentials.  Manifest
    callbacks close over those resources and remain compatible with the
    existing integration-specific config/client modules.
    """

    def __init__(self) -> None:
        self._manifests: dict[str, IntegrationManifest] = {}
        self._activated: set[str] = set()

    def register(self, manifest: IntegrationManifest) -> None:
        if not manifest.name.strip():
            raise ValueError("Integration name cannot be empty")
        if manifest.name in self._manifests:
            raise ValueError(f"Integration already registered: {manifest.name}")
        self._manifests[manifest.name] = manifest

    def get(self, name: str) -> IntegrationManifest | None:
        return self._manifests.get(name)

    def listAll(self) -> list[IntegrationManifest]:
        return list(self._manifests.values())

    def activate(self, name: str, tool_registry: Any) -> str | None:
        manifest = self._manifests.get(name)
        if manifest is None:
            raise KeyError(f"Integration not registered: {name}")
        if name in self._activated:
            return None
        if manifest.enabled is not None and not manifest.enabled():
            return None
        message = manifest.register_tools(tool_registry) if manifest.register_tools else None
        self._activated.add(name)
        return message

    def activateAll(self, tool_registry: Any) -> dict[str, str | None]:
        result: dict[str, str | None] = {}
        for manifest in self._manifests.values():
            result[manifest.name] = self.activate(manifest.name, tool_registry)
        return result

    def setActive(self, name: str, active: bool) -> None:
        """Update activation after an integration has been reconfigured live."""
        if name not in self._manifests:
            raise KeyError(f"Integration not registered: {name}")
        if active:
            self._activated.add(name)
        else:
            self._activated.discard(name)

    def activeNames(self) -> frozenset[str]:
        return frozenset(self._activated)
