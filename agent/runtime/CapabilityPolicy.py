from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from agent.tools.ToolDefinition import ToolDefinition


@dataclass(frozen=True)
class CapabilityPolicy:
    """Compute the tools visible to one owner or workflow.

    The policy is intentionally independent of ``ToolRegistry`` and approval
    state.  Approval still decides whether an advertised write/shell tool may
    execute; this class only answers whether a tool belongs in the model's
    current capability surface.  Empty metadata keeps old tools compatible.
    """

    context_type: str = "session"
    capabilities: frozenset[str] = field(default_factory=frozenset)
    allowed_tool_names: frozenset[str] | None = None

    def allows(self, definition: ToolDefinition) -> bool:
        if self.allowed_tool_names is not None and definition.name not in self.allowed_tool_names:
            return False
        if definition.contexts and self.context_type not in definition.contexts:
            return False
        if self.capabilities and definition.capabilities:
            if not definition.capabilities.issubset(self.capabilities):
                return False
        elif self.capabilities and not definition.capabilities:
            # An unannotated legacy tool cannot be inferred to be safe for a
            # restricted workflow.  Explicit allow-lists may still expose it.
            if self.allowed_tool_names is None:
                return False
        return True

    def filter(self, definitions: Iterable[ToolDefinition]) -> list[ToolDefinition]:
        return [definition for definition in definitions if self.allows(definition)]
