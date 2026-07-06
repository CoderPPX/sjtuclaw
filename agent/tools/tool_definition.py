from typing import Any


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
    ) -> None:
        self._name = name
        self._description = description
        self._parameters = parameters or {
            "type": "object",
            "properties": {},
        }

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def parameters(self) -> dict[str, Any]:
        return self._parameters
