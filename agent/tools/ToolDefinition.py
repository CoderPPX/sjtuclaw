from typing import Any


# Safety levels (README §5.3). read_only tools execute without approval;
# write/shell tools go through the ApprovalManager.
SAFETY_READ_ONLY = "read_only"
SAFETY_WRITE = "write"
SAFETY_SHELL = "shell"


class ToolDefinition:
    """Provider-agnostic definition of a tool.

    All tools are defined using this class. ProviderAdapters convert
    these to provider-specific formats (OpenAI function schema, etc.).
    """

    def __init__(
        self,
        name: str,
        description: str = "",
        parameters: dict[str, Any] | None = None,
        safety_level: str = SAFETY_READ_ONLY,
    ) -> None:
        self._name = name
        self._description = description
        self._parameters = parameters or {
            "type": "object",
            "properties": {},
        }
        self._safety_level = safety_level

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def parameters(self) -> dict[str, Any]:
        return self._parameters

    @property
    def safety_level(self) -> str:
        """read_only | write | shell. Drives approval gating (README §5.3)."""
        return self._safety_level
