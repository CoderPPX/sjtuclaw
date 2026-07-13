from pydantic import BaseModel, Field


class ModelConfig(BaseModel):
    """Configuration for a single LLM model."""

    type: str = Field(..., pattern=r"^(openai|anthropic)$")
    base_url: str
    api_key: str
    model: str
    max_tokens: int = 8192
