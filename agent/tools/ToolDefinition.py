from typing import Any, Iterable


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
        *,
        capabilities: Iterable[str] | None = None,
        contexts: Iterable[str] | None = None,
        side_effects: str = "none",
        integration: str = "",
    ) -> None:
        self._name = name
        self._description = description
        self._parameters = parameters or {
            "type": "object",
            "properties": {},
        }
        self._safety_level = safety_level
        # These fields are deliberately optional.  Existing third-party tools
        # which only provide ``name`` and ``safety_level`` keep their legacy
        # behavior until they opt into capability filtering.
        inferred_integration = integration
        inferred_capabilities = set(capabilities or ())
        inferred_contexts = set(contexts or ())
        inferred_side_effects = side_effects
        # Keep metadata close to the existing tool names while integrations
        # migrate incrementally.  Explicit constructor values always win.
        if not inferred_integration:
            if name.startswith(("search_shuiyuan", "check_shuiyuan", "read_shuiyuan", "get_shuiyuan", "like_shuiyuan", "react_shuiyuan", "create_shuiyuan", "reply_shuiyuan")):
                inferred_integration = "shuiyuan"
            elif name.startswith("canvas_"):
                inferred_integration = "canvas"
            elif name.startswith("mcp__"):
                inferred_integration = "mcp"
        if not inferred_capabilities and inferred_integration:
            if inferred_integration == "shuiyuan":
                inferred_capabilities.add("shuiyuan.read" if safety_level == SAFETY_READ_ONLY else "shuiyuan.write")
            elif inferred_integration == "canvas":
                inferred_capabilities.add("canvas.read" if safety_level == SAFETY_READ_ONLY else "canvas.write")
            elif inferred_integration == "mcp":
                inferred_capabilities.add("mcp.call")
        if not inferred_contexts and inferred_integration:
            inferred_contexts.update({"session", "chat"} if safety_level == SAFETY_READ_ONLY else {"session"})
        if inferred_side_effects == "none" and safety_level != SAFETY_READ_ONLY:
            inferred_side_effects = "external_write" if inferred_integration else safety_level
        self._capabilities = frozenset(inferred_capabilities)
        self._contexts = frozenset(inferred_contexts)
        self._side_effects = inferred_side_effects
        self._integration = inferred_integration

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
    def safetyLevel(self) -> str:
        """read_only | write | shell. Drives approval gating (README §5.3)."""
        return self._safety_level

    @property
    def capabilities(self) -> frozenset[str]:
        """Fine-grained permissions requested by this tool."""
        return self._capabilities

    @property
    def contexts(self) -> frozenset[str]:
        """Owner contexts in which this tool may be advertised.

        An empty set means the tool has not opted into the new policy system;
        callers should use their existing allow-list as a compatibility
        fallback in that case.
        """
        return self._contexts

    @property
    def sideEffects(self) -> str:
        """Declared side effects, e.g. ``none`` or ``external_write``."""
        return self._side_effects

    @property
    def integration(self) -> str:
        """Owning integration name, such as ``shuiyuan`` or ``canvas``."""
        return self._integration
