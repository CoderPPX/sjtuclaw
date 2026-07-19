"""Multimodal document OCR backend (plan §3.3, §5).

A Protocol so the DocumentParser can OCR rendered page images through any
vision-capable backend. The LLM implementation calls LLMClient.visionMarkdown.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from agent.providers.LLMClient import LLMClient


class MultimodalDocumentBackend(Protocol):
    """Convert a rendered document page image into Markdown."""

    def convertPage(self, image: bytes, page: int, source: str) -> str: ...


class LLMMultimodalDocumentBackend:
    """OCR and understand page layout through a configured vision model."""

    def __init__(
        self,
        client: "LLMClient",
        max_tokens: int | None = None,
    ) -> None:
        self._client: "LLMClient" = client
        self._max_tokens: int | None = max_tokens

    def convertPage(self, image: bytes, page: int, source: str) -> str:
        prompt = (
            f"Convert page {page} of {source} into faithful Markdown. "
            "Preserve headings, paragraphs, lists, tables, footnotes, chart captions, "
            "units, signs and decimal places. Do not summarize, infer, translate, or "
            "invent missing text. Use Markdown tables when the cells are legible; mark "
            "uncertain characters as [unclear]. Return only the page Markdown."
        )
        return self._client.visionMarkdown(image, prompt, "image/png", self._max_tokens)
