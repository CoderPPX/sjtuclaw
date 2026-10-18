from __future__ import annotations

from agent.UserMessages import LocalizedText

from typing import Annotated, Any, Literal
from decimal import Decimal
import re

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator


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
                    LocalizedText("errors.configInvalid", "anthropic_thinking requires token budgets for: " + ", ".join(missing))
                )
        return self


def parseContextSize(value: Any) -> int:
    """Parse decimal token counts, including K/M; never round fractions."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(LocalizedText('errors.contextInvalid', "context size must be an integer or decimal K/M string"))
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*", str(value))
    if not match:
        raise ValueError(LocalizedText('errors.contextInvalid', "invalid context size"))
    number = Decimal(match[1]) * {"": 1, "k": 1000, "m": 1000000}[match[2].lower()]
    if number != number.to_integral_value() or not 1 <= number <= 1000000:
        raise ValueError(LocalizedText('errors.contextInvalid', "context size must be a whole token count from 1 to 1M"))
    return int(number)


DEFAULT_MAX_OUTPUT_TOKENS = 50_000
OutputTokenCount = Annotated[int, BeforeValidator(parseContextSize), Field(ge=1, le=1_000_000)]


class ContextConfig(BaseModel):
    context_size: int = 1_000_000
    compaction_threshold: int = 900_000

    @model_validator(mode="before")
    @classmethod
    def contextDefaults(cls, value: Any) -> Any:
        if isinstance(value, dict) and "compaction_threshold" not in value:
            value = dict(value)
            value["compaction_threshold"] = parseContextSize(value.get("context_size", 1000000)) * 9 // 10
        return value

    @field_validator("context_size", "compaction_threshold", mode="before")
    @classmethod
    def parseSize(cls, value: Any) -> int:
        return parseContextSize(value)

    @model_validator(mode="after")
    def validateContext(self) -> "ContextConfig":
        if self.compaction_threshold >= self.context_size:
            raise ValueError(LocalizedText('errors.contextInvalid', "compaction_threshold must be smaller than context_size"))
        reserve = getattr(self, "max_tokens", 0)
        if reserve + min(2048, max(1, self.context_size // 100)) >= self.context_size:
            raise ValueError(LocalizedText('errors.outputReserve', "context_size must leave input space after max_tokens and safety reserve"))
        return self


class ModelDefinition(ContextConfig):
    max_tokens: OutputTokenCount = DEFAULT_MAX_OUTPUT_TOKENS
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
            raise ValueError(LocalizedText('errors.configInvalid', "provider name must not be empty"))
        if not self.base_url.strip():
            raise ValueError(LocalizedText('errors.configInvalid', "provider base_url must not be empty"))
        if not self.models:
            raise ValueError(LocalizedText('errors.configInvalid', "provider must contain at least one model"))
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
    default: ModelReference | None = None
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validateReferences(self) -> "ModelCatalogConfig":
        if not self.providers and self.default is None:
            return self
        if not self.providers or self.default is None:
            raise ValueError(LocalizedText('errors.configInvalid', "providers and default model must be configured together"))
        for provider_id in self.providers:
            if not provider_id.strip():
                raise ValueError(LocalizedText('errors.configInvalid', "provider ids must not be empty"))
        provider = self.providers.get(self.default.provider_id)
        if provider is None:
            raise ValueError(LocalizedText('errors.configInvalid', f"default provider '{self.default.provider_id}' does not exist"))
        model = provider.models.get(self.default.model_name)
        if model is None:
            raise ValueError(
                LocalizedText('errors.configInvalid', f"default model '{self.default.model_name}' does not exist in provider "
                f"'{self.default.provider_id}'")
            )
        return self


class ModelConfig(ContextConfig):
    """Flattened immutable configuration for one resolved provider/model."""

    type: str = Field(..., pattern=r"^(openai|anthropic)$")
    base_url: str
    api_key: str
    model: str
    max_tokens: OutputTokenCount = DEFAULT_MAX_OUTPUT_TOKENS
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
