from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Effort = Literal["low", "medium", "high", "xhigh"]
EFFORT_LEVELS: tuple[Effort, ...] = ("low", "medium", "high", "xhigh")
DEFAULT_EFFORT: Effort = "medium"
ProviderProtocol = Literal["openai_chat", "anthropic_messages"]


class ModelCapabilities(BaseModel):
    tools: bool = True
    vision: bool = False


class ReasoningConfig(BaseModel):
    wire_format: Literal[
        "none",
        "reasoning_effort",
        "openrouter_reasoning",
        "anthropic_thinking",
        "enable_thinking",
    ] = "none"
    budgets: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validateBudgets(self) -> "ReasoningConfig":
        if self.wire_format == "anthropic_thinking":
            missing = [effort for effort in EFFORT_LEVELS if effort not in self.budgets]
            if missing:
                raise ValueError(
                    "anthropic_thinking requires token budgets for: " + ", ".join(missing)
                )
        return self


class ModelDefinition(BaseModel):
    max_tokens: int = Field(default=8192, ge=1)
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)
    reasoning: ReasoningConfig = Field(default_factory=ReasoningConfig)


class ProviderConfig(BaseModel):
    name: str
    protocol: ProviderProtocol
    base_url: str
    api_key: str
    models: dict[str, ModelDefinition]

    @model_validator(mode="after")
    def validateProvider(self) -> "ProviderConfig":
        if not self.name.strip():
            raise ValueError("provider name must not be empty")
        if not self.base_url.strip():
            raise ValueError("provider base_url must not be empty")
        if not self.models:
            raise ValueError("provider must contain at least one model")
        return self


class ModelReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    model_name: str

    @model_validator(mode="before")
    @classmethod
    def migrateModelId(cls, value: Any) -> Any:
        if not isinstance(value, dict) or "model_name" in value or "model_id" not in value:
            return value
        migrated = dict(value)
        migrated["model_name"] = migrated.pop("model_id")
        return migrated


class ModelSelection(ModelReference):
    effort: Effort = DEFAULT_EFFORT

    @model_validator(mode="before")
    @classmethod
    def migrateLegacySelection(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        migrated = dict(value)
        if "model_name" not in migrated and "model_id" in migrated:
            migrated["model_name"] = migrated.pop("model_id")
        if migrated.get("effort") in {None, "none"}:
            migrated["effort"] = DEFAULT_EFFORT
        return migrated


class ModelCatalogConfig(BaseModel):
    version: Literal[3] = 3
    default: ModelReference
    providers: dict[str, ProviderConfig]

    @model_validator(mode="after")
    def validateReferences(self) -> "ModelCatalogConfig":
        if not self.providers:
            raise ValueError("providers must not be empty")
        for provider_id in self.providers:
            if not provider_id.strip():
                raise ValueError("provider ids must not be empty")
        provider = self.providers.get(self.default.provider_id)
        if provider is None:
            raise ValueError(f"default provider '{self.default.provider_id}' does not exist")
        model = provider.models.get(self.default.model_name)
        if model is None:
            raise ValueError(
                f"default model '{self.default.model_name}' does not exist in provider "
                f"'{self.default.provider_id}'"
            )
        return self


class ModelConfig(BaseModel):
    """Flattened immutable configuration for one resolved provider/model."""

    type: str = Field(..., pattern=r"^(openai|anthropic)$")
    base_url: str
    api_key: str
    model: str
    max_tokens: int = 8192
    provider_id: str = ""
    model_name: str = ""
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)
    reasoning: ReasoningConfig = Field(default_factory=ReasoningConfig)


class LLMRequestOptions(BaseModel):
    model_config = ConfigDict(frozen=True)

    effort: Effort = DEFAULT_EFFORT


def selectionFrom(value: ModelSelection | dict[str, Any] | None) -> ModelSelection | None:
    if value is None or isinstance(value, ModelSelection):
        return value
    return ModelSelection.model_validate(value)
